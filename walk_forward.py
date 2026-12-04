"""Run exploratory expanding-window experiments without changing the active model."""

import argparse
import json
import sqlite3
from pathlib import Path

import pandas as pd

from q_learning import (FEATURES, QLearningAgent, create_run_directory, fit_feature_bins,
                        load_symbols_file, prepare_bars, train_agent)
from scheduled_backtest import scheduled_backtest


def load_experiment_data(database, symbols, start, end):
    prepared_frames = []
    raw_frames = []
    with sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True) as connection:
        connection.execute("PRAGMA query_only = ON")
        for symbol in symbols:
            bars = pd.read_sql_query(
                "SELECT symbol, ts_utc, high, low, close, volume FROM bars_5m "
                "WHERE symbol = ? AND ts_utc >= ? AND ts_utc < ? ORDER BY ts_utc",
                connection, params=(symbol, start, end),
            )
            if bars.empty:
                raise ValueError(f"No bars for {symbol} in the requested period")
            prepared = prepare_bars(bars, require_next=False)
            prepared["symbol"] = symbol
            prepared_frames.append(prepared)
            bars["timestamp"] = pd.to_datetime(bars["ts_utc"], utc=True)
            local = bars["timestamp"].dt.tz_convert("America/New_York")
            minutes = local.dt.hour * 60 + local.dt.minute
            bars = bars.loc[(minutes >= 570) & (minutes < 960)].copy()
            bars["session_date"] = local.loc[bars.index].dt.date
            raw_frames.append(bars[["symbol", "timestamp", "session_date", "close"]])
    prepared = pd.concat(prepared_frames, ignore_index=True)
    raw = pd.concat(raw_frames, ignore_index=True)
    raw = raw.merge(prepared[["symbol", "timestamp", *FEATURES, "volume_ratio_12"]],
                    on=["symbol", "timestamp"], how="left", validate="one_to_one")
    return prepared, raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--symbols-file", type=Path, default=Path("paper_universe.json"))
    parser.add_argument("--start", required=True, help="Inclusive ISO date")
    parser.add_argument("--end", required=True, help="Exclusive ISO date")
    parser.add_argument("--train-sessions", type=int, default=50)
    parser.add_argument("--fold-sessions", type=int, default=15)
    parser.add_argument("--folds", type=int, default=2)
    parser.add_argument("--reserve-sessions", type=int, default=15)
    parser.add_argument("--episodes", type=int, default=3)
    parser.add_argument("--seeds", type=int, nargs="+", default=[20, 21])
    parser.add_argument("--cost-bps", type=float, default=5.0)
    parser.add_argument("--run-root", type=Path, default=Path("runs"))
    parser.add_argument("--evaluate-models", type=Path, nargs="+",
                        help="Evaluate existing models over the requested period instead of training")
    args = parser.parse_args()
    if min(args.train_sessions, args.fold_sessions, args.folds, args.reserve_sessions, args.episodes) < 1:
        parser.error("Session counts, folds and episodes must be positive")
    if args.cost_bps < 0 or args.start >= args.end:
        parser.error("Cost must be nonnegative and start must precede end")

    symbols = load_symbols_file(args.symbols_file)
    print(f"Loading {len(symbols)} symbols", flush=True)
    samples, raw = load_experiment_data(args.db, symbols, args.start, args.end)
    if args.evaluate_models:
        run = create_run_directory(args.run_root)
        summaries = []
        for model_path in args.evaluate_models:
            agent, document = QLearningAgent.load(model_path)
            if set(document["symbol"].split("+")) != set(symbols):
                raise ValueError(f"Model universe differs from requested universe: {model_path}")
            for threshold, volume in ((0.0, None), (0.02, None), (0.0, 1.0)):
                result = scheduled_backtest(agent, raw, args.cost_bps, min_edge=threshold,
                                            min_entry_volume_ratio=volume)
                trades = pd.DataFrame(result.pop("trades"))
                index = len(summaries) + 1
                trades.to_csv(run / f"evaluation_{index:02d}_trades.csv", index=False)
                pd.DataFrame(result.pop("equity")).to_csv(run / f"evaluation_{index:02d}_equity.csv", index=False)
                summary = {"model": str(model_path), "start": args.start,
                           "end_exclusive": args.end, "min_entry_edge_pct": threshold,
                           "min_entry_volume_ratio": volume,
                           "completed_trades": len(trades),
                           "average_net_trade_pct": float(trades["net_return_pct"].mean()) if len(trades) else None,
                           "average_holding_hours": float(trades["holding_hours"].mean()) if len(trades) else None,
                           "losing_trades": int((trades["net_return_pct"] < 0).sum()) if len(trades) else 0,
                           **result}
                summaries.append(summary)
                print(json.dumps(summary), flush=True)
                pd.DataFrame(summaries).to_csv(run / "summary.csv", index=False)
        (run / "config.json").write_text(json.dumps({
            "mode": "existing models", "start": args.start, "end_exclusive": args.end,
            "symbols": symbols, "cost_bps": args.cost_bps,
            "warning": "Exploratory evaluation: these dates and models were inspected previously."
        }, indent=2) + "\n", encoding="utf-8")
        print(f"Results saved to {run}", flush=True)
        return
    dates = sorted(samples["session_date"].unique())
    needed = args.train_sessions + args.folds * args.fold_sessions + args.reserve_sessions
    if len(dates) < needed:
        raise ValueError(f"Need {needed} sessions, found {len(dates)}")
    dates = dates[-needed:]
    run = create_run_directory(args.run_root)
    (run / "config.json").write_text(json.dumps({
        "start": args.start, "end_exclusive": args.end, "symbols": symbols,
        "train_sessions": args.train_sessions, "fold_sessions": args.fold_sessions,
        "folds": args.folds, "reserve_sessions": args.reserve_sessions,
        "reserved_dates": [str(dates[-args.reserve_sessions]), str(dates[-1])],
        "episodes": args.episodes, "seeds": args.seeds, "cost_bps": args.cost_bps,
        "entry_variants": [{"min_edge_pct": 0.0}, {"min_edge_pct": 0.02},
                   {"min_edge_pct": 0.0, "min_volume_ratio": 1.0}],
        "warning": "Exploratory historical data may have been used in prior research; reserved dates are not necessarily untouched.",
    }, indent=2) + "\n", encoding="utf-8")
    summaries = []
    for fold in range(args.folds):
        train_end = args.train_sessions + fold * args.fold_sessions
        train_dates = dates[:train_end]
        validation_dates = dates[train_end:train_end + args.fold_sessions]
        training = samples.loc[samples["session_date"].isin(train_dates)
                               & samples["next_bar_valid"] & samples["next_return_pct"].notna()]
        evaluation = raw.loc[raw["session_date"].isin(validation_dates)]
        bins = fit_feature_bins(training)
        for seed in args.seeds:
            name = f"fold_{fold + 1}_seed_{seed}"
            print(f"Training {name}: {len(training)} samples", flush=True)
            agent = train_agent(training, bins, episodes=args.episodes,
                                transaction_cost_bps=args.cost_bps, seed=seed)
            agent.save(run / f"{name}.json", "+".join(symbols), args.cost_bps)
            for threshold, volume in ((0.0, None), (0.02, None), (0.0, 1.0)):
                result = scheduled_backtest(agent, evaluation, args.cost_bps, min_edge=threshold,
                                            min_entry_volume_ratio=volume)
                prefix = f"{name}_edge_{threshold:.2f}_volume_{volume}"
                pd.DataFrame(result.pop("trades")).to_csv(run / f"{prefix}_trades.csv", index=False)
                pd.DataFrame(result.pop("equity")).to_csv(run / f"{prefix}_equity.csv", index=False)
                summary = {"fold": fold + 1, "seed": seed, "min_entry_edge_pct": threshold,
                           "min_entry_volume_ratio": volume,
                           "train_start": str(train_dates[0]), "train_end": str(train_dates[-1]),
                           "validation_start": str(validation_dates[0]),
                           "validation_end": str(validation_dates[-1]), **result}
                summaries.append(summary)
                print(json.dumps(summary), flush=True)
                pd.DataFrame(summaries).to_csv(run / "summary.csv", index=False)
    print(f"Results saved to {run}", flush=True)


if __name__ == "__main__":
    main()