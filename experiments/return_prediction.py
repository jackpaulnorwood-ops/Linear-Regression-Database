"""Chronological research-only return prediction with explicit label delays."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression, LogisticRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from experiments.feature_signal import END, FOLDS, SEEDS, START, SYMBOLS
from experiments.mean_reversion import load_bars
from q_learning import FEATURES


HORIZONS = (15, 30, 60, 120)
EXTRA_FEATURES = ("volume_ratio_12", "sma_distance_12_pct",
                  "range_position_12_pct", "decision_minute")
FEATURE_SETS = {"q_features": tuple(FEATURES), "extended": (*FEATURES, *EXTRA_FEATURES)}


def build_candidates(bars, horizon):
    """Select solely from current/past data, before future labels are attached."""
    data = bars.replace([np.inf, -np.inf], np.nan)
    present = data[list(FEATURE_SETS["extended"])].notna().all(axis=1)
    # Decision bar closes at decision_minute; use a fixed normal-close clock.
    clock = data["decision_minute"] + horizon <= 960
    result = data.loc[present & clock].copy()
    result["target_time"] = result["timestamp"] + pd.Timedelta(minutes=horizon)
    return result.sort_values(["symbol", "timestamp"]).reset_index(drop=True)


def attach_labels(candidates, bars):
    """First observed close at or after the horizon, never an interpolation."""
    frames = []
    for symbol, group in candidates.groupby("symbol", sort=True):
        future = bars.loc[bars["symbol"] == symbol, ["timestamp", "close"]].sort_values("timestamp")
        future = future.rename(columns={"timestamp": "label_time", "close": "label_close"})
        labeled = pd.merge_asof(
            group.sort_values("target_time"), future,
            left_on="target_time", right_on="label_time", direction="forward",
        )
        labeled["target_pct"] = (labeled["label_close"] / labeled["close"] - 1) * 100
        labeled["label_delay_minutes"] = (
            labeled["label_time"] - labeled["target_time"]
        ).dt.total_seconds() / 60
        frames.append(labeled)
    if not frames:
        raise ValueError("No candidates available for labeling")
    return pd.concat(frames, ignore_index=True)


def split_fold(data, start, end):
    start_ts, end_ts = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC")
    # Label interval must finish strictly before the first validation decision.
    train_candidates = data.loc[data["timestamp"] < start_ts]
    train = train_candidates.loc[train_candidates["label_time"].notna()
                                 & (train_candidates["label_time"] + pd.Timedelta(minutes=5) < start_ts)]
    candidates = data.loc[(data["timestamp"] >= start_ts) & (data["timestamp"] < end_ts)]
    matured = candidates["label_time"].notna() & (
        candidates["label_time"] + pd.Timedelta(minutes=5) < end_ts
    )
    validation = candidates.copy().reset_index(drop=True)
    validation["outcome_observed"] = matured.to_numpy()
    if train.empty or validation.empty or not matured.any():
        raise ValueError(f"Insufficient training or validation data for {start}–{end}")
    coverage = {
        "training_candidates": len(train_candidates), "training_labeled": len(train),
        "training_censored_or_purged": len(train_candidates) - len(train),
        "validation_candidates": len(candidates), "validation_labeled": int(matured.sum()),
        "validation_censored": int((~matured).sum()),
        "validation_by_symbol": {},
    }
    for symbol, rows in candidates.groupby("symbol", sort=True):
        observed = matured.loc[rows.index]
        labeled = rows.loc[observed]
        coverage["validation_by_symbol"][symbol] = {
            "candidates": len(rows), "labeled": len(labeled),
            "censored": int((~observed).sum()),
            "delayed": int((labeled["label_delay_minutes"] > 0).sum()),
            "delay_over_60m": int((labeled["label_delay_minutes"] > 60).sum()),
            "max_delay_minutes": float(labeled["label_delay_minutes"].max()) if len(labeled) else None,
        }
    return train.reset_index(drop=True), validation, coverage


def model_factory(name, seed):
    if name == "linear":
        return make_pipeline(StandardScaler(), LinearRegression())
    if name == "ridge":
        return make_pipeline(StandardScaler(), Ridge(alpha=100.0))
    if name == "logistic":
        return make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=500))
    if name == "forest":
        return RandomForestRegressor(n_estimators=30, max_depth=5, min_samples_leaf=100,
                                     n_jobs=2, random_state=seed)
    if name == "boosting":
        return HistGradientBoostingRegressor(max_iter=60, max_leaf_nodes=7,
                                              learning_rate=0.05, min_samples_leaf=100,
                                              early_stopping=False, random_state=seed)
    raise ValueError(f"Unknown model: {name}")


def correlation(left, right, method):
    x, y = pd.Series(left), pd.Series(right)
    if x.nunique() < 2 or y.nunique() < 2:
        return None
    value = x.corr(y, method=method)
    return float(value) if pd.notna(value) else None


def scores(actual, prediction, classification=False, no_direction=False):
    actual, prediction = np.asarray(actual), np.asarray(prediction)
    up = actual > 0
    result = {
        "n": len(actual),
        "directional_accuracy": (None if no_direction else
                                 float(np.mean((prediction > (0.5 if classification else 0)) == up))),
        "pearson": correlation(prediction, actual, "pearson"),
        "spearman": correlation(prediction, actual, "spearman"),
    }
    if classification:
        result.update(mse=None, mae=None,
                      brier=float(np.mean((prediction - up.astype(float)) ** 2)))
    else:
        result.update(mse=float(np.mean((prediction - actual) ** 2)),
                      mae=float(np.mean(np.abs(prediction - actual))), brier=None)
    return result


def bootstrap_daily_skill(validation, actual, prediction, reference):
    """Resample entire sessions for daily equal-weight mean MSE improvement."""
    improvement = (actual - reference) ** 2 - (actual - prediction) ** 2
    daily = pd.DataFrame({"date": validation["session_date"], "gain": improvement})
    values = daily.groupby("date", sort=True)["gain"].mean().to_numpy()
    if len(values) < 10:
        return None
    rng = np.random.default_rng(42)
    samples = rng.choice(values, size=(1000, len(values)), replace=True).mean(axis=1)
    return {"days": len(values), "mean": float(values.mean()),
            "lower_95": float(np.quantile(samples, 0.025)),
            "upper_95": float(np.quantile(samples, 0.975))}


def permutation_mse(model, validation, features, actual, original_mse):
    """Offline within-symbol/session permutation; not a decision-time input."""
    rng = np.random.default_rng(42)
    groups = list(validation.groupby(["symbol", "session_date"], sort=True).indices.values())
    x = validation[list(features)].copy()
    result = {}
    for feature in features:
        values = x[feature].to_numpy().copy()
        shuffled = values.copy()
        for indices in groups:
            shuffled[indices] = rng.permutation(values[indices])
        perturbed = x.copy()
        perturbed[feature] = shuffled
        pred = model.predict(perturbed)
        result[feature] = float(np.mean((actual - pred) ** 2) - original_mse)
    return result


def run(bars):
    output = {"settings": {"start": START, "end_exclusive": END, "folds": FOLDS,
                           "symbols": SYMBOLS, "horizons_minutes": HORIZONS,
                           "random_seeds": SEEDS, "feature_sets": FEATURE_SETS},
              "folds": []}
    for fold_number, (start, end) in enumerate(FOLDS, 1):
        fold = {"fold": fold_number, "validation_start": start,
                "validation_end_exclusive": end, "horizons": {}}
        for horizon in HORIZONS:
            candidates = build_candidates(bars, horizon)
            train, all_validation, coverage = split_fold(attach_labels(candidates, bars), start, end)
            observed = all_validation["outcome_observed"].to_numpy()
            va = all_validation.loc[observed].reset_index(drop=True)
            y_train, y = train["target_pct"].to_numpy(), va["target_pct"].to_numpy()
            mean = float(y_train.mean())
            means_by_symbol = train.groupby("symbol")["target_pct"].mean()
            per_symbol_mean = all_validation["symbol"].map(means_by_symbol).to_numpy()
            if np.isnan(per_symbol_mean).any():
                raise ValueError("A validation symbol has no training labels")
            trend = np.where(va["trend_390_pct"].isna(), "unknown",
                             np.where(va["trend_390_pct"] > 1, "bull",
                                      np.where(va["trend_390_pct"] < -1, "bear", "sideways")))
            vol_cutoffs = train.groupby("symbol")["volatility_12_pct"].quantile(0.8)
            vol = np.where(va["volatility_12_pct"] > va["symbol"].map(vol_cutoffs),
                           "high_vol", "lower_vol")
            fold_result = {"coverage": coverage, "training_mean_pct": mean,
                           "training_means_by_symbol": means_by_symbol.to_dict(),
                           "training_up_fraction": float(np.mean(y_train > 0)),
                           "models": {}}
            entries = [
                ("zero", None, None, np.zeros(len(all_validation)), False),
                ("historical_mean", None, None, np.full(len(all_validation), mean), False),
                ("symbol_historical_mean", None, None, per_symbol_mean, False),
                ("historical_direction", None, None,
                 np.full(len(all_validation), float(np.mean(y_train > 0))), True),
            ]
            for feature_name, features in FEATURE_SETS.items():
                for name in ("linear", "ridge", "logistic", "forest", "boosting"):
                    for seed in (SEEDS if name in ("forest", "boosting") else (0,)):
                        model = model_factory(name, seed)
                        classification = name == "logistic"
                        model.fit(train[list(features)], (y_train > 0).astype(int) if classification else y_train)
                        pred = (model.predict_proba(all_validation[list(features)])[:, 1] if classification
                                else model.predict(all_validation[list(features)]))
                        key = f"{feature_name}:{name}:seed{seed}"
                        entries.append((key, model, features, pred, classification))
            for name, model, features, pred, classification in entries:
                pred = np.asarray(pred)[observed]
                result = {"overall": scores(y, pred, classification, no_direction=name == "zero"),
                          "by_symbol": {}, "by_regime": {}, "by_delay": {}}
                for symbol in SYMBOLS:
                    mask = va["symbol"].to_numpy() == symbol
                    result["by_symbol"][symbol] = scores(y[mask], pred[mask], classification,
                                                         no_direction=name == "zero")
                for label in ("bull", "bear", "sideways", "unknown", "high_vol", "lower_vol"):
                    mask = trend == label if label in ("bull", "bear", "sideways", "unknown") else vol == label
                    if mask.any():
                        result["by_regime"][label] = scores(y[mask], pred[mask], classification,
                                                           no_direction=name == "zero")
                for label, mask in (("on_time", va["label_delay_minutes"].to_numpy() == 0),
                                    ("delayed", va["label_delay_minutes"].to_numpy() > 0)):
                    if mask.any():
                        result["by_delay"][label] = scores(y[mask], pred[mask], classification,
                                                          no_direction=name == "zero")
                if not classification and model is not None:
                    result["daily_mse_improvement_vs_mean"] = bootstrap_daily_skill(va, y, pred, mean)
                    if name.startswith("extended:") and name.endswith("seed0"):
                        result["within_session_permutation_mse_increase"] = permutation_mse(
                            model, va, features, y, result["overall"]["mse"]
                        )
                fold_result["models"][name] = result
            fold["horizons"][str(horizon)] = fold_result
            print(f"Completed fold {fold_number}, horizon {horizon}", flush=True)
        output["folds"].append(fold)
    return output


def write_datasets(bars, directory):
    """Export all decision-time candidates, including unavailable outcomes."""
    directory.mkdir(parents=True, exist_ok=True)
    columns = ["symbol", "timestamp", "session_date", "close",
               *FEATURE_SETS["extended"], "trend_390_pct",
               "target_time", "label_time", "target_pct", "label_delay_minutes"]
    for horizon in HORIZONS:
        dataset = attach_labels(build_candidates(bars, horizon), bars)
        dataset[columns].to_csv(directory / f"candidates_{horizon}min.csv", index=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dataset-dir", type=Path,
                        help="Optionally export candidate datasets, including unavailable labels")
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        bars = load_bars(args.db)
        if args.dataset_dir is not None:
            write_datasets(bars, args.dataset_dir)
        result = run(bars)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
