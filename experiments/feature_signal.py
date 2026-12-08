"""Exploratory chronological feature and fixed-horizon trading study.

Run from the repository root with PYTHONPATH=. See FEATURE_SIGNAL_REPORT.md.
"""

import argparse
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from q_learning import FEATURES, fit_feature_bins, prepare_bars, state_key
from walk_forward import scheduled_training_events, train_scheduled_agent


SYMBOLS = ("AAPL", "MSFT", "SPY")
EXTRA = ("volume_ratio_12", "sma_distance_12_pct", "range_position_12_pct")
ALL_FEATURES = (*FEATURES, *EXTRA)
HORIZONS = (1, 3, 12)
FOLDS = (
    ("2025-01-01", "2025-07-01"),
    ("2025-07-01", "2026-01-01"),
    ("2026-01-01", "2026-09-02"),
)
START = "2024-01-01"
END = "2026-09-02"
SEEDS = (0, 1, 2)


def load_data(database):
    frames = []
    with sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True) as db:
        db.execute("PRAGMA query_only = ON")
        for symbol in SYMBOLS:
            bars = pd.read_sql_query(
                "SELECT symbol, ts_utc, high, low, close, volume FROM bars_5m "
                "WHERE symbol = ? AND ts_utc >= ? AND ts_utc < ? ORDER BY ts_utc",
                db, params=(symbol, START, END),
            )
            if bars.empty:
                raise ValueError(f"No data for {symbol}")
            prepared = prepare_bars(bars, require_next=False)
            prepared["symbol"] = symbol
            frames.append(prepared)
    return pd.concat(frames, ignore_index=True)


def add_regimes(data):
    """Use only the last available close of previous sessions."""
    data = data.sort_values(["symbol", "timestamp"]).copy()
    daily = data.groupby(["symbol", "session_date"], sort=True)["close"].last().reset_index()
    grouped = daily.groupby("symbol", sort=False)["close"]
    daily["prior_trend_pct"] = (grouped.shift(1) / grouped.shift(21) - 1) * 100
    daily["daily_return"] = grouped.pct_change(fill_method=None)
    daily["prior_volatility_pct"] = daily.groupby("symbol", sort=False)["daily_return"].transform(
        lambda values: values.shift(1).rolling(20, min_periods=20).std() * 100
    )
    return data.merge(
        daily[["symbol", "session_date", "prior_trend_pct", "prior_volatility_pct"]],
        on=["symbol", "session_date"], validate="many_to_one",
    )


def make_samples(data, horizon):
    """Fixed non-overlapping slots: decide at t, enter t+1 close, exit t+1+h close."""
    pieces = []
    for _, day in data.groupby(["symbol", "session_date"], sort=True):
        day = day.sort_values("timestamp").copy().reset_index(drop=True)
        next_time = day["timestamp"].shift(-1)
        exit_time = day["timestamp"].shift(-(horizon + 1))
        # All feature rows inside the trade must be present at five-minute intervals.
        continuous = day["timestamp"].diff().eq(pd.Timedelta(minutes=5)).rolling(
            horizon + 1, min_periods=horizon + 1
        ).sum().shift(-(horizon + 1)).eq(horizon + 1)
        valid = continuous & (next_time - day["timestamp"] == pd.Timedelta(minutes=5))
        day["target_pct"] = (day["close"].shift(-(horizon + 1)) / day["close"].shift(-1) - 1) * 100
        day["entry_timestamp"] = next_time
        day["exit_timestamp"] = exit_time
        day = day.loc[valid & day[list(ALL_FEATURES)].notna().all(axis=1)].copy()
        if day.empty:
            continue
        chosen = []
        last_exit = None
        for index, row in day.iterrows():
            if last_exit is None or row["timestamp"] >= last_exit:
                chosen.append(index)
                last_exit = row["exit_timestamp"]
        pieces.append(day.loc[chosen])
    if not pieces:
        raise ValueError("No complete fixed-horizon samples")
    return pd.concat(pieces, ignore_index=True)


def safe_corr(left, right, method="spearman"):
    value = pd.Series(left).corr(pd.Series(right), method=method)
    return float(value) if pd.notna(value) else None


def metrics(samples, prediction, cost_bps, dates, horizon, observed_bars):
    """Independent symbol sleeves, rebalanced daily; missing symbol-days are cash."""
    selected = samples.loc[np.asarray(prediction, dtype=bool)].copy()
    rate = cost_bps / 10000
    selected["trade_multiplier"] = (1 + selected["target_pct"] / 100) * (1 - rate) / (1 + rate)
    daily_sleeves = selected.groupby(["session_date", "symbol"])["trade_multiplier"].prod()
    daily = daily_sleeves.sub(1).groupby("session_date").sum().reindex(dates, fill_value=0) / len(SYMBOLS)
    curve = (1 + daily).cumprod()
    peaks = np.maximum.accumulate(np.r_[1.0, curve.to_numpy()])[1:]
    final = float(curve.iloc[-1])
    trades = selected["trade_multiplier"] - 1
    gross_profit = float(trades[trades > 0].sum())
    gross_loss = float(-trades[trades < 0].sum())
    sd = float(daily.std(ddof=1))
    return {
        "return_pct": (final - 1) * 100,
        "annualized_return_pct": (final ** (252 / len(daily)) - 1) * 100,
        "sharpe": float(daily.mean() / sd * np.sqrt(252)) if sd else 0.0,
        "max_drawdown_pct": float(np.max((peaks - curve.to_numpy()) / peaks) * 100),
        "trades": int(len(selected)),
        "win_rate_pct": float((trades > 0).mean() * 100) if len(trades) else 0.0,
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "exposure_pct": float(len(selected) * horizon / observed_bars * 100),
    }


def buy_hold(data, cost_bps):
    """Equal initial capital sleeves, bought at the second observed feature bar."""
    rate = cost_bps / 10000
    result = []
    for symbol in SYMBOLS:
        rows = data.loc[data["symbol"] == symbol].sort_values("timestamp")
        if len(rows) < 2:
            raise ValueError(f"Insufficient buy-and-hold bars for {symbol}")
        result.append(float(rows.iloc[-1]["close"] / rows.iloc[1]["close"]) / (1 + rate))
    return (sum(result) / len(result) - 1) * 100


def residualize_by_day(frame, column):
    return frame[column] - frame.groupby(["symbol", "session_date"])[column].transform("mean")


def daily_ic_interval(frame, feature):
    """Bootstrap session-level cross-sectional ICs; overlapping bars are not IID."""
    daily = []
    for _, session in frame.groupby("session_date", sort=True):
        symbol_ics = []
        for _, group in session.groupby("symbol", sort=True):
            if len(group) >= 5:
                ic = safe_corr(group[feature].reset_index(drop=True),
                               group["target_pct"].reset_index(drop=True))
                if ic is not None:
                    symbol_ics.append(ic)
        if symbol_ics:
            daily.append(np.mean(symbol_ics))
    if len(daily) < 10:
        return None
    values = np.asarray(daily)
    rng = np.random.default_rng(42)
    boot = rng.choice(values, size=(1000, len(values)), replace=True).mean(axis=1)
    return {"days": len(values), "mean": float(values.mean()),
            "lower_95": float(np.quantile(boot, 0.025)),
            "upper_95": float(np.quantile(boot, 0.975))}


def analyze(data):
    output = {"settings": {"symbols": SYMBOLS, "start": START, "end_exclusive": END,
                           "folds": FOLDS, "horizons": HORIZONS, "seeds": SEEDS},
              "folds": []}
    for fold_number, (validation_start, validation_end) in enumerate(FOLDS, 1):
        train = data.loc[data["timestamp"] < pd.Timestamp(validation_start, tz="UTC")].copy()
        valid = data.loc[(data["timestamp"] >= pd.Timestamp(validation_start, tz="UTC"))
                         & (data["timestamp"] < pd.Timestamp(validation_end, tz="UTC"))].copy()
        bins = fit_feature_bins(train)
        events = scheduled_training_events(train)
        agents = {seed: train_scheduled_agent(events, bins, 10, 5.0, seed) for seed in SEEDS}
        volatility_cutoff = float(train.drop_duplicates(["symbol", "session_date"])["prior_volatility_pct"].median())
        fold = {"fold": fold_number, "train_start": str(train["session_date"].min()),
                "train_end": str(train["session_date"].max()), "validation_start": validation_start,
                "validation_end_exclusive": validation_end, "volatility_cutoff_pct": volatility_cutoff,
                "horizons": {}}
        for horizon in HORIZONS:
            tr = make_samples(train, horizon)
            va = make_samples(valid, horizon)
            dates = sorted(valid["session_date"].unique())
            observed_bars = len(valid)
            configs = {
                **{f"single:{name}": [name] for name in ALL_FEATURES},
                "original": list(FEATURES),
                "expanded": list(ALL_FEATURES),
                **{f"without:{name}": [f for f in ALL_FEATURES if f != name] for name in ALL_FEATURES},
            }
            target = va["target_pct"].to_numpy()
            truth_mean = float(tr["target_pct"].mean())
            baseline_mse = float(np.mean((target - truth_mean) ** 2))
            models = {}
            for name, features in configs.items():
                model = make_pipeline(StandardScaler(), Ridge(alpha=100.0))
                model.fit(tr[features], tr["target_pct"])
                pred = model.predict(va[features])
                mse = float(np.mean((target - pred) ** 2))
                models[name] = {
                    "mse": mse,
                    "oos_r2_vs_train_mean": 1 - mse / baseline_mse,
                    "spearman": safe_corr(pred, target),
                    "strategies": {str(cost): metrics(va, pred > 0.1, cost, dates, horizon, observed_bars)
                                   for cost in (5, 15)},
                }
            feature_ic = {}
            for feature in ALL_FEATURES:
                feature_ic[feature] = {
                    "raw": safe_corr(va[feature], va["target_pct"]),
                    "within_day": safe_corr(residualize_by_day(va, feature),
                                            residualize_by_day(va, "target_pct")),
                    "daily_ic_bootstrap": daily_ic_interval(va, feature),
                    "by_symbol": {
                        symbol: safe_corr(group[feature], group["target_pct"])
                        for symbol, group in va.groupby("symbol")
                    },
                }
            regimes = pd.Series(np.where(va["prior_trend_pct"] > 2, "bull",
                                np.where(va["prior_trend_pct"] < -2, "bear", "sideways")),
                                index=va.index).where(va["prior_trend_pct"].notna())
            vol_regime = pd.Series(np.where(va["prior_volatility_pct"] > volatility_cutoff,
                                           "high_vol", "low_vol"), index=va.index).where(
                                               va["prior_volatility_pct"].notna())
            regime_stats = {}
            for regime in ("bull", "bear", "sideways", "high_vol", "low_vol"):
                mask = regimes.eq(regime) if regime in ("bull", "bear", "sideways") else vol_regime.eq(regime)
                group = va.loc[mask]
                regime_stats[regime] = {
                    "samples": len(group),
                    "sessions": int(group["session_date"].nunique()),
                    "mean_target_pct": float(group["target_pct"].mean()) if len(group) else None,
                    "ic": {feature: safe_corr(group[feature].reset_index(drop=True),
                                               group["target_pct"].reset_index(drop=True))
                           for feature in ALL_FEATURES} if len(group) else {},
                }
            strategies = {
                "cash": np.zeros(len(va), dtype=bool),
                "always_long": np.ones(len(va), dtype=bool),
                "momentum": va["return_12_pct"].to_numpy() > 0,
            }
            for seed, agent in agents.items():
                strategies[f"q_seed_{seed}"] = np.array([
                    agent.q_values.get(state_key(row._asdict(), 0, bins), [0.0, 0.0])[1]
                    > agent.q_values.get(state_key(row._asdict(), 0, bins), [0.0, 0.0])[0]
                    for row in va.itertuples(index=False)
                ])
            for regime in regime_stats:
                mask = regimes.eq(regime) if regime in ("bull", "bear", "sideways") else vol_regime.eq(regime)
                for name, signals in strategies.items():
                    chosen = va.loc[mask & signals, "target_pct"]
                    net = (1 + chosen / 100) * (1 - 0.0005) / (1 + 0.0005) - 1
                    regime_stats[regime].setdefault("trading", {})[name] = {
                        "trades": len(net), "mean_net_trade_pct": float(net.mean() * 100) if len(net) else None,
                    }
            fold["horizons"][str(horizon)] = {
                "training_samples": len(tr), "validation_samples": len(va),
                "training_samples_by_symbol": tr.groupby("symbol").size().to_dict(),
                "validation_samples_by_symbol": va.groupby("symbol").size().to_dict(),
                "buy_hold_return_pct": {str(cost): buy_hold(valid, cost) for cost in (5, 15)},
                "correlations": feature_ic,
                "feature_correlations": va[list(ALL_FEATURES)].corr(method="spearman").to_dict(),
                "regimes": regime_stats, "models": models,
                "strategies": {name: {str(cost): metrics(va, pred, cost, dates, horizon, observed_bars)
                                      for cost in (5, 15)}
                               for name, pred in strategies.items()},
            }
        output["folds"].append(fold)
        print(f"Completed fold {fold_number}", flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = analyze(add_regimes(load_data(args.db)))
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
