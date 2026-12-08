"""Reproduce the rejected counterfactual-update research comparison."""

import argparse
import json
from pathlib import Path

import numpy as np

from q_learning import QLearningAgent, state_key, training_reward
from scheduled_backtest import scheduled_backtest
from walk_forward import (
    fit_research_bins,
    load_experiment_data,
    scheduled_training_events,
    train_scheduled_agent,
)


def counterfactual_agent(events, bins, episodes, cost, seed):
    agent = QLearningAgent(bins, seed=seed)
    trajectories = []
    for _, symbol_events in events.groupby("symbol", sort=True):
        rows = list(symbol_events.itertuples(index=False))
        if len(rows) < 2:
            continue
        keys = [(state_key(row._asdict(), 0, bins), state_key(row._asdict(), 1, bins))
                for row in rows]
        trajectories.append((keys, [row.scheduled_return_pct for row in rows[:-1]]))
    for _ in range(episodes):
        for trajectory_index in agent.rng.permutation(len(trajectories)):
            keys, returns = trajectories[trajectory_index]
            for index, next_return in enumerate(returns):
                terminal = index == len(returns) - 1
                for choice in agent.rng.permutation(4):
                    position, action = divmod(int(choice), 2)
                    reward = training_reward(position, action, next_return, cost, 0, terminal)
                    next_key = "" if terminal else keys[index + 1][action]
                    agent.update(keys[index][position], action, reward, next_key, terminal)
    return agent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    samples, raw = load_experiment_data(
        args.db, ["AAPL", "MSFT", "SPY"], "2025-10-01", "2026-10-01"
    )
    dates = sorted(samples["session_date"].unique())[-140:]
    if len(dates) < 140:
        raise ValueError(f"Expected 140 sessions, got {len(dates)}")
    print("Reserved dates (not evaluated):", dates[-20], dates[-1], flush=True)
    results = []
    for fold in range(3):
        train_end = 60 + fold * 20
        train_dates = dates[:train_end]
        valid_dates = dates[train_end:train_end + 20]
        training = samples.loc[samples["session_date"].isin(train_dates)
                               & samples["next_bar_valid"] & samples["next_return_pct"].notna()]
        bins = fit_research_bins(training, 5)
        events = scheduled_training_events(raw.loc[raw["session_date"].isin(train_dates)])
        validation = raw.loc[raw["session_date"].isin(valid_dates)]
        for seed in range(3):
            for name in ("baseline", "counterfactual"):
                train = train_scheduled_agent if name == "baseline" else counterfactual_agent
                agent = train(events, bins, 10, 5.0, seed)
                for cost in (5.0, 15.0):
                    report = scheduled_backtest(agent, validation, cost)
                    report.pop("equity")
                    trades = report.pop("trades")
                    record = {
                        "fold": fold + 1, "train_start": str(train_dates[0]),
                        "train_end": str(train_dates[-1]),
                        "validation_start": str(valid_dates[0]),
                        "validation_end": str(valid_dates[-1]),
                        "seed": seed, "algorithm": name, "cost_bps": cost,
                        "completed_trades": len(trades), **report,
                    }
                    results.append(record)
                    print(json.dumps(record), flush=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
