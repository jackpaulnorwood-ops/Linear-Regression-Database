"""Causal, research-only replay of fixed-horizon intraday entry signals."""

import argparse
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.feature_signal import END, FOLDS, SEEDS, START, SYMBOLS
from q_learning import FEATURES, fit_feature_bins, prepare_bars, state_key
from walk_forward import scheduled_training_events, train_scheduled_agent


SIGNAL_FEATURES = ("return_1_pct", "return_3_pct", "return_12_pct",
                   "sma_distance_12_pct", "range_position_12_pct")
HORIZONS = (1, 3, 12)


def load_bars(database):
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
            bars["timestamp"] = pd.to_datetime(bars["ts_utc"], utc=True, errors="coerce")
            for col in ("high", "low", "close", "volume"):
                bars[col] = pd.to_numeric(bars[col], errors="coerce")
            bars = bars.dropna(subset=["timestamp", "high", "low", "close", "volume"])
            bars = bars.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
            if (bars["close"] <= 0).any():
                raise ValueError(f"Non-positive price in {symbol}")
            local = bars["timestamp"].dt.tz_convert("America/New_York")
            minutes = local.dt.hour * 60 + local.dt.minute
            bars = bars.loc[(minutes >= 570) & (minutes < 960)].copy()
            local = bars["timestamp"].dt.tz_convert("America/New_York")
            bars["session_date"] = local.dt.date
            bars["decision_minute"] = local.dt.hour * 60 + local.dt.minute + 5
            bars["trend_390_pct"] = (bars["close"] / bars["close"].shift(390) - 1) * 100
            columns = list(dict.fromkeys([*FEATURES, *SIGNAL_FEATURES, "volume_ratio_12"]))
            bars = bars.merge(prepared[["timestamp", *columns]], on="timestamp",
                              how="left", validate="one_to_one")
            frames.append(bars)
    return pd.concat(frames, ignore_index=True)


def fit_thresholds(training):
    thresholds = {}
    for symbol in SYMBOLS:
        rows = training.loc[training["symbol"] == symbol]
        if rows.empty:
            raise ValueError(f"Missing training data for {symbol}")
        values = {}
        for name in SIGNAL_FEATURES:
            sample = rows[name].dropna()
            if sample.empty:
                raise ValueError(f"No training feature {name} for {symbol}")
            values[name] = {"low": float(sample.quantile(0.1)), "high": float(sample.quantile(0.9))}
        vol = rows["volatility_12_pct"].dropna()
        if vol.empty:
            raise ValueError(f"No training volatility for {symbol}")
        values["volatility_12_pct"] = {"high": float(vol.quantile(0.8))}
        thresholds[symbol] = values
    return thresholds


def entry_signal(row, kind, thresholds, agent=None):
    if not all(pd.notna(getattr(row, feature)) for feature in FEATURES):
        return False
    limits = thresholds[row.symbol]
    if kind == "cash":
        return False
    if kind in ("all", "buy_hold"):
        return True
    if kind in ("q_fixed", "q_adaptive"):
        values = agent.q_values.get(state_key(row._asdict(), 0, agent.bins), [0.0, 0.0])
        return values[1] > values[0]
    if kind == "momentum":
        return row.return_12_pct > max(0.0, limits["return_12_pct"]["high"])
    if kind == "lowvol_reversal":
        return (row.return_12_pct < min(0.0, limits["return_12_pct"]["low"])
                and row.volatility_12_pct <= limits["volatility_12_pct"]["high"])
    if kind not in SIGNAL_FEATURES:
        raise ValueError(f"Unknown strategy {kind}")
    value = getattr(row, kind)
    if pd.isna(value):
        return False
    low = limits[kind]["low"]
    return value < (low if kind == "range_position_12_pct" else min(0.0, low))


def replay_symbol(bars, kind, horizon, cost_bps, thresholds, agent=None):
    """Orders use the first observed close after submission, without future-data filters."""
    rate = cost_bps / 10000
    cash, quantity = 1.0, 0.0
    pending = None
    deadline = None
    current_trade = None
    closed = []
    equity_rows = []
    signals = []
    for row in bars.sort_values("timestamp").itertuples(index=False):
        now = row.timestamp + pd.Timedelta(minutes=5)
        if pending is not None and now > pending["submitted"]:
            if pending["side"] == "buy":
                quantity = cash / (row.close * (1 + rate))
                spent = cash
                cash = 0.0
                current_trade = {
                    **pending, "entry_time": now, "entry_price": row.close,
                    "spent": spent, "entry_delay_minutes":
                    (now - pending["submitted"]).total_seconds() / 60,
                }
                deadline = now + pd.Timedelta(minutes=5 * horizon)
            else:
                cash = quantity * row.close * (1 - rate)
                quantity = 0.0
                closed.append({
                    **current_trade, "exit_time": now,
                    "exit_delay_minutes": (now - pending["submitted"]).total_seconds() / 60,
                    "exit_trigger_delay_minutes": pending.get("trigger_delay_minutes", 0.0),
                    "gross_return_pct": (row.close / current_trade["entry_price"] - 1) * 100,
                    "net_return_pct": (cash / current_trade["spent"] - 1) * 100,
                })
                current_trade, deadline = None, None
            pending = None
        scheduled = (now.hour % 2 == 0 and now.minute in (0, 5, 10)
                     and 570 <= row.decision_minute < 960)
        if kind == "q_adaptive" and quantity and pending is None and scheduled:
            if all(pd.notna(getattr(row, feature)) for feature in FEATURES):
                values = agent.q_values.get(state_key(row._asdict(), 1, agent.bins), [0.0, 0.0])
                if values[1] <= values[0]:
                    pending = {"side": "sell", "submitted": now,
                               "trigger_delay_minutes": (now - deadline).total_seconds() / 60}
        if kind not in ("buy_hold", "q_adaptive") and quantity and deadline is not None and now >= deadline and pending is None:
            # Exit is submitted at the target close and fills no earlier than the next observed close.
            pending = {"side": "sell", "submitted": now}
        if not quantity and pending is None:
            latest_entry_minute = 960 - (5 * horizon + 10)
            eligible = scheduled if kind == "q_adaptive" else 635 <= row.decision_minute <= latest_entry_minute
            if eligible and entry_signal(row, kind, thresholds, agent):
                limits = thresholds[row.symbol]
                regime = ("down" if row.return_12_pct < limits["return_12_pct"]["low"] else
                          "up" if row.return_12_pct > limits["return_12_pct"]["high"] else "middle")
                trend = ("unknown" if pd.isna(row.trend_390_pct) else
                         "bull" if row.trend_390_pct > 1 else
                         "bear" if row.trend_390_pct < -1 else "sideways")
                pending = {
                    "side": "buy", "submitted": now, "symbol": row.symbol,
                    "regime": regime, "trend_regime": trend,
                    "high_vol": row.volatility_12_pct > limits["volatility_12_pct"]["high"],
                    "time_bucket": "morning" if row.decision_minute < 720 else "afternoon",
                }
                signals.append({"timestamp": str(now), "symbol": row.symbol})
        equity_rows.append({"session_date": row.session_date,
                            "equity": cash + quantity * row.close,
                            "exposure": quantity * row.close / (cash + quantity * row.close)})
    return {"equity": equity_rows, "trades": closed, "signals": signals,
            "open_position": bool(quantity), "pending_order": pending is not None}


def summarize(results):
    daily = []
    for symbol, result in results.items():
        frame = pd.DataFrame(result["equity"])
        if frame.empty:
            raise ValueError(f"No evaluation bars for {symbol}")
        close = frame.groupby("session_date", sort=True)["equity"].last().rename(symbol)
        daily.append(close)
    daily = pd.concat(daily, axis=1).sort_index().ffill().fillna(1.0)
    equity = daily.mean(axis=1)
    returns = equity.pct_change(fill_method=None)
    returns.iloc[0] = equity.iloc[0] - 1
    peaks = np.maximum.accumulate(np.r_[1.0, equity.to_numpy()])[1:]
    sd = float(returns.std(ddof=1))
    trades = [trade for result in results.values() for trade in result["trades"]]
    net = np.array([t["net_return_pct"] for t in trades])
    wins, losses = net[net > 0], net[net < 0]
    groups = {}
    for field in ("symbol", "regime", "trend_regime", "high_vol", "time_bucket"):
        groups[field] = {}
        for value in sorted({str(t[field]) for t in trades}):
            selected = [t for t in trades if str(t[field]) == value]
            groups[field][value] = {
                "trades": len(selected),
                "gross_mean_pct": float(np.mean([t["gross_return_pct"] for t in selected])),
                "net_mean_pct": float(np.mean([t["net_return_pct"] for t in selected])),
                "net_sum_pct": float(sum(t["net_return_pct"] for t in selected)),
            }
    return {
        "return_pct": float((equity.iloc[-1] - 1) * 100),
        "annualized_return_pct": float((equity.iloc[-1] ** (252 / len(equity)) - 1) * 100),
        "sharpe": float(returns.mean() / sd * np.sqrt(252)) if sd else 0.0,
        "max_drawdown_pct": float(np.max((peaks - equity.to_numpy()) / peaks) * 100),
        "trades": len(trades), "win_rate_pct": float(len(wins) / len(net) * 100) if len(net) else 0.0,
        "profit_factor": float(wins.sum() / -losses.sum()) if len(losses) else None,
        "exposure_pct": float(np.mean([e["exposure"] for r in results.values() for e in r["equity"]]) * 100),
        "open_positions": sum(r["open_position"] for r in results.values()),
        "pending_orders": sum(r["pending_order"] for r in results.values()),
        "signals": sum(len(r["signals"]) for r in results.values()),
        "delayed_entries": sum(t["entry_delay_minutes"] > 5 for t in trades),
        "delayed_exits": sum(t["exit_delay_minutes"] > 5 for t in trades),
        "late_exit_triggers": sum(t["exit_trigger_delay_minutes"] > 0 for t in trades),
        "max_entry_delay_minutes": max((t["entry_delay_minutes"] for t in trades), default=0),
        "max_exit_delay_minutes": max((t["exit_delay_minutes"] for t in trades), default=0),
        "max_exit_trigger_delay_minutes": max((t["exit_trigger_delay_minutes"] for t in trades), default=0),
        "groups": groups,
    }


def run(data):
    output = {"settings": {"start": START, "end_exclusive": END, "folds": FOLDS,
                           "symbols": SYMBOLS, "seeds": SEEDS, "horizons": HORIZONS},
              "folds": []}
    for index, (start, end) in enumerate(FOLDS, 1):
        training = data.loc[data["timestamp"] < pd.Timestamp(start, tz="UTC")].copy()
        valid = data.loc[(data["timestamp"] >= pd.Timestamp(start, tz="UTC"))
                         & (data["timestamp"] < pd.Timestamp(end, tz="UTC"))].copy()
        thresholds = fit_thresholds(training)
        valid_features = training.dropna(subset=FEATURES)
        bins = fit_feature_bins(valid_features)
        events = scheduled_training_events(training)
        agents = {seed: train_scheduled_agent(events, bins, 10, 5.0, seed) for seed in SEEDS}
        fold = {"fold": index, "train_end": str(training["session_date"].max()),
                "validation_start": start, "validation_end_exclusive": end,
                "thresholds": thresholds, "runs": {}}
        for horizon in HORIZONS:
            fold["runs"][str(horizon)] = {}
            for name in (*SIGNAL_FEATURES, "lowvol_reversal", "momentum", "all", "cash", "buy_hold",
                         *[f"q_fixed_seed_{seed}" for seed in SEEDS],
                         *[f"q_adaptive_seed_{seed}" for seed in SEEDS]):
                agent = agents[int(name.rsplit("_", 1)[-1])] if name.startswith("q_") else None
                kind = name.rsplit("_seed_", 1)[0] if agent is not None else name
                reports = {}
                for cost in (5, 15):
                    symbol_results = {
                        symbol: replay_symbol(valid.loc[valid["symbol"] == symbol],
                                              kind, horizon, cost, thresholds, agent)
                        for symbol in SYMBOLS
                    }
                    reports[str(cost)] = summarize(symbol_results)
                fold["runs"][str(horizon)][name] = reports
        output["folds"].append(fold)
        print(f"Completed fold {index}", flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(load_bars(args.db))
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
