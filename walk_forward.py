"""Run exploratory expanding-window experiments without changing the active model."""

import argparse
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from q_learning import (FEATURES, QLearningAgent, create_run_directory, fit_feature_bins,
                        load_symbols_file, prepare_bars, state_key, train_agent,
                        training_reward)
from scheduled_backtest import scheduled_backtest


def save_candidate(agent, path, symbols, cost_bps, metadata):
    agent.save(path, "+".join(symbols), cost_bps, metadata)


def ensemble_agents(agents):
    if not agents or any(agent.bins != agents[0].bins for agent in agents):
        raise ValueError("An ensemble needs agents with identical feature bins")
    combined = QLearningAgent(agents[0].bins)
    keys = set().union(*(agent.q_values.keys() for agent in agents))
    for key in keys:
        combined.q_values[key] = [
            sum(agent.q_values.get(key, [0.0, 0.0])[action] for agent in agents) / len(agents)
            for action in (0, 1)
        ]
    return combined


def fit_research_bins(training, bins_per_feature):
    if bins_per_feature < 2:
        raise ValueError("bins_per_feature must be at least two")
    if bins_per_feature == 5:
        return fit_feature_bins(training)
    quantiles = [index / bins_per_feature for index in range(1, bins_per_feature)]
    return {feature: [float(value) for value in training[feature].quantile(quantiles)]
            for feature in FEATURES}


def scheduled_training_events(bars):
    data = bars.sort_values(["symbol", "timestamp"]).copy()
    local = data["timestamp"].dt.tz_convert("America/New_York")
    local_date = local.dt.date
    last_bar = data.groupby(local_date)["timestamp"].transform("max")
    decision_time = data["timestamp"] + pd.Timedelta(minutes=5)
    decision_local = decision_time.dt.tz_convert("America/New_York")
    minutes = decision_local.dt.hour * 60 + decision_local.dt.minute
    next_timestamp = data.groupby("symbol")["timestamp"].shift(-1)
    data["fill_price"] = data.groupby("symbol")["close"].shift(-1)
    eligible = ((decision_time.dt.hour % 2 == 0)
                & decision_time.dt.minute.isin([0, 5, 10])
                & (minutes >= 570) & (minutes < 960)
                & (data["timestamp"] < last_bar)
                & (next_timestamp == data["timestamp"] + pd.Timedelta(minutes=5))
                & data[FEATURES].notna().all(axis=1)
                & (data["fill_price"] > 0))
    events = data.loc[eligible].copy()
    events["next_fill_price"] = events.groupby("symbol")["fill_price"].shift(-1)
    events["scheduled_return_pct"] = (events["next_fill_price"] / events["fill_price"] - 1) * 100
    return events


def train_scheduled_agent(events, bins, episodes, transaction_cost_bps, seed):
    agent = QLearningAgent(bins, seed=seed)
    trajectories = []
    for _, symbol_events in events.groupby("symbol", sort=True):
        rows = list(symbol_events.itertuples(index=False))
        if len(rows) < 2:
            continue
        keys = [(state_key(row._asdict(), 0, bins), state_key(row._asdict(), 1, bins))
                for row in rows]
        returns = [row.scheduled_return_pct for row in rows[:-1]]
        trajectories.append((keys, returns))
    if not trajectories:
        raise ValueError("Not enough scheduled decision events for training")
    for episode in range(episodes):
        epsilon = 1.0 + (0.05 - 1.0) * episode / max(episodes - 1, 1)
        for keys, returns in trajectories:
            position = 0
            for index, next_return in enumerate(returns):
                key = keys[index][position]
                action = agent.choose_action(key, epsilon)
                terminal = index == len(returns) - 1
                reward = training_reward(position, action, next_return,
                                         transaction_cost_bps, 0.0, terminal)
                next_key = "" if terminal else keys[index + 1][action]
                agent.update(key, action, reward, next_key, terminal)
                position = action
    return agent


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
    parser.add_argument("--training-mode", choices=("per-bar", "scheduled"), default="per-bar")
    parser.add_argument("--bins-per-feature", type=int, default=5)
    parser.add_argument("--ensemble", action="store_true", help="Evaluate an equal-weight seed ensemble per fold")
    parser.add_argument("--seeds", type=int, nargs="+", default=[20, 21])
    parser.add_argument("--cost-bps", type=float, default=5.0)
    parser.add_argument("--training-cost-bps", type=float,
                        help="Position-change penalty during training; defaults to evaluation cost")
    parser.add_argument("--entry-edges", type=float, nargs="+", default=[0.0, 0.02])
    parser.add_argument("--min-market-return-pct", type=float,
                        help="Require this mean 12-bar return across fresh symbols for new entries")
    parser.add_argument("--run-root", type=Path, default=Path("runs"))
    parser.add_argument("--evaluate-models", type=Path, nargs="+",
                        help="Evaluate existing models over the requested period instead of training")
    args = parser.parse_args()
    if min(args.train_sessions, args.fold_sessions, args.folds, args.reserve_sessions, args.episodes) < 1:
        parser.error("Session counts, folds and episodes must be positive")
    if args.bins_per_feature < 2:
        parser.error("bins-per-feature must be at least two")
    if (args.cost_bps < 0 or (args.training_cost_bps is not None and args.training_cost_bps < 0)
            or any(edge < 0 for edge in args.entry_edges) or args.start >= args.end):
        parser.error("Cost must be nonnegative and start must precede end")
    training_cost = args.cost_bps if args.training_cost_bps is None else args.training_cost_bps
    variants = [(threshold, None) for threshold in args.entry_edges] + [(0.0, 1.0)]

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
            for threshold, volume in variants:
                result = scheduled_backtest(agent, raw, args.cost_bps, min_edge=threshold,
                                            min_entry_volume_ratio=volume,
                                            min_market_return_pct=args.min_market_return_pct)
                trades = pd.DataFrame(result.pop("trades"))
                index = len(summaries) + 1
                trades.to_csv(run / f"evaluation_{index:02d}_trades.csv", index=False)
                pd.DataFrame(result.pop("equity")).to_csv(run / f"evaluation_{index:02d}_equity.csv", index=False)
                summary = {"model": str(model_path), "start": args.start,
                           "end_exclusive": args.end, "min_entry_edge_pct": threshold,
                           "min_entry_volume_ratio": volume,
                           "min_market_return_pct": args.min_market_return_pct,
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
            "models": [str(path) for path in args.evaluate_models],
            "entry_edges": args.entry_edges, "min_market_return_pct": args.min_market_return_pct,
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
        "episodes": args.episodes, "training_mode": args.training_mode,
        "bins_per_feature": args.bins_per_feature,
        "ensemble": args.ensemble,
        "seeds": args.seeds, "cost_bps": args.cost_bps,
        "training_cost_bps": training_cost,
        "min_market_return_pct": args.min_market_return_pct,
        "entry_variants": [{"min_edge_pct": edge, "min_volume_ratio": volume}
                   for edge, volume in variants],
        "warning": "Exploratory historical data may have been used in prior research; reserved dates are not necessarily untouched.",
    }, indent=2) + "\n", encoding="utf-8")
    summaries = []
    training_records = []
    for fold in range(args.folds):
        train_end = args.train_sessions + fold * args.fold_sessions
        train_dates = dates[:train_end]
        validation_dates = dates[train_end:train_end + args.fold_sessions]
        training = samples.loc[samples["session_date"].isin(train_dates)
                               & samples["next_bar_valid"] & samples["next_return_pct"].notna()]
        evaluation = raw.loc[raw["session_date"].isin(validation_dates)]
        bins = fit_research_bins(training, args.bins_per_feature)
        events = (scheduled_training_events(raw.loc[raw["session_date"].isin(train_dates)])
              if args.training_mode == "scheduled" else None)
        members = []
        member_metadata = []

        def evaluate_candidate(agent, name, seed, metadata):
            for threshold, volume in variants:
                result = scheduled_backtest(agent, evaluation, args.cost_bps, min_edge=threshold,
                                            min_entry_volume_ratio=volume,
                                            min_market_return_pct=args.min_market_return_pct)
                prefix = f"{name}_edge_{threshold}_volume_{volume}"
                pd.DataFrame(result.pop("trades")).to_csv(run / f"{prefix}_trades.csv", index=False)
                pd.DataFrame(result.pop("equity")).to_csv(run / f"{prefix}_equity.csv", index=False)
                summary = {"fold": fold + 1, "seed": seed, "min_entry_edge_pct": threshold,
                           "min_entry_volume_ratio": volume,
                           "min_market_return_pct": args.min_market_return_pct,
                           "training_started_at_utc": metadata["started_at_utc"],
                           "training_finished_at_utc": metadata["finished_at_utc"],
                           "training_duration_seconds": metadata["duration_seconds"],
                           "train_start": str(train_dates[0]), "train_end": str(train_dates[-1]),
                           "validation_start": str(validation_dates[0]),
                           "validation_end": str(validation_dates[-1]), **result}
                summaries.append(summary)
                print(json.dumps(summary), flush=True)
                pd.DataFrame(summaries).to_csv(run / "summary.csv", index=False)

        for seed in args.seeds:
            name = f"fold_{fold + 1}_seed_{seed}"
            print(f"Training {name}: {len(training)} samples", flush=True)
            started_at = datetime.now(timezone.utc)
            training_record = {"name": name, "status": "running",
                               "started_at_utc": started_at.isoformat(),
                               "finished_at_utc": None, "duration_seconds": None,
                               "train_start": str(train_dates[0]), "train_end": str(train_dates[-1]),
                               "seed": seed, "episodes": args.episodes,
                               "mode": args.training_mode, "training_cost_bps": training_cost,
                               "bins_per_feature": args.bins_per_feature}
            training_records.append(training_record)
            pd.DataFrame(training_records).to_csv(run / "training.csv", index=False)
            training_clock = time.perf_counter()
            if events is None:
                agent = train_agent(training, bins, episodes=args.episodes,
                                    transaction_cost_bps=training_cost, seed=seed)
            else:
                agent = train_scheduled_agent(events, bins, args.episodes, training_cost, seed)
            finished_at = datetime.now(timezone.utc)
            metadata = {"started_at_utc": started_at.isoformat(),
                        "finished_at_utc": finished_at.isoformat(),
                        "duration_seconds": round(time.perf_counter() - training_clock, 3),
                        "train_start": str(train_dates[0]), "train_end": str(train_dates[-1]),
                        "seed": seed, "episodes": args.episodes, "fold": fold + 1,
                        "mode": args.training_mode,
                        "bins_per_feature": args.bins_per_feature,
                        "training_cost_bps": training_cost, "evaluation_cost_bps": args.cost_bps,
                        "scheduled_events": len(events) if events is not None else None}
            training_record.update(status="completed", finished_at_utc=metadata["finished_at_utc"],
                                   duration_seconds=metadata["duration_seconds"])
            pd.DataFrame(training_records).to_csv(run / "training.csv", index=False)
            save_candidate(agent, run / f"{name}.json", symbols, args.cost_bps, metadata)
            print(f"Training finished: {finished_at.isoformat()}", flush=True)
            members.append(agent)
            member_metadata.append(metadata)
            evaluate_candidate(agent, name, seed, metadata)
        if args.ensemble:
            name = f"fold_{fold + 1}_ensemble"
            agent = ensemble_agents(members)
            metadata = {"started_at_utc": min(member["started_at_utc"] for member in member_metadata),
                        "finished_at_utc": max(member["finished_at_utc"] for member in member_metadata),
                        "duration_seconds": sum(member["duration_seconds"] for member in member_metadata),
                        "created_at_utc": datetime.now(timezone.utc).isoformat(),
                        "mode": "equal_weight_ensemble", "members": member_metadata}
            save_candidate(agent, run / f"{name}.json", symbols, args.cost_bps, metadata)
            evaluate_candidate(agent, name, "ensemble", metadata)
    print(f"Results saved to {run}", flush=True)


if __name__ == "__main__":
    main()