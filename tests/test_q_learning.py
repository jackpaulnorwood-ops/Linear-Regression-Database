import csv
import json
import unittest
from tempfile import TemporaryDirectory
from argparse import Namespace
from pathlib import Path

import pandas as pd

from scheduled_backtest import scheduled_backtest
from walk_forward import (ensemble_agents, fit_research_bins, save_candidate,
                          scheduled_training_events, train_scheduled_agent)
from q_learning import (
    FEATURES,
    QLearningAgent,
    RandomPolicy,
    TRIAL_LOG_FIELDS,
    append_trial_log,
    backtest,
    create_run_directory,
    create_trial_visualizations,
    fit_feature_bins,
    limit_session_history,
    load_symbols_file,
    prepare_bars,
    run_trial,
    state_key,
    train_agent,
    training_reward,
)


def make_bars(count: int = 40) -> pd.DataFrame:
    timestamps = pd.date_range(
        "2025-01-02 14:30:00+00:00", periods=count, freq="5min"
    )
    close = [100 + index * 0.1 for index in range(count)]
    return pd.DataFrame(
        {
            "ts_utc": timestamps,
            "high": [value + 0.1 for value in close],
            "low": [value - 0.1 for value in close],
            "close": close,
            "volume": [1000] * count,
        }
    )


class QLearningTests(unittest.TestCase):
    def test_candidate_saves_training_timestamps(self):
        bins = {feature: [0.0] for feature in FEATURES}
        metadata = {"started_at_utc": "2026-12-04T10:00:00+00:00",
                    "finished_at_utc": "2026-12-04T10:05:00+00:00"}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "candidate.json"
            save_candidate(QLearningAgent(bins), path, ["AAPL"], 5.0, metadata)
            agent, document = QLearningAgent.load(path)
        self.assertEqual(document["training"], metadata)
        self.assertEqual(agent.bins, bins)

    def test_ensemble_averages_only_compatible_seed_models(self):
        bins = {feature: [0.0] for feature in FEATURES}
        first = QLearningAgent(bins)
        second = QLearningAgent(bins)
        first.q_values["state"] = [2.0, 4.0]
        combined = ensemble_agents([first, second])
        self.assertEqual(combined.q_values["state"], [1.0, 2.0])
        with self.assertRaises(ValueError):
            ensemble_agents([first, QLearningAgent({feature: [1.0] for feature in FEATURES})])

    def test_research_bins_are_fit_from_training_data(self):
        training = pd.DataFrame({feature: [0.0, 3.0, 6.0] for feature in FEATURES})
        bins = fit_research_bins(training, 3)
        self.assertEqual(bins[FEATURES[0]], [2.0, 4.0])
        with self.assertRaises(ValueError):
            fit_research_bins(training, 1)

    def test_scheduled_training_events_use_next_bar_fills_and_overnight_return(self):
        rows = []
        for timestamp, price in [("2025-01-02T15:55Z", 90),
                                 ("2025-01-02T16:00Z", 100),
                                 ("2025-01-03T15:55Z", 110),
                                 ("2025-01-03T16:00Z", 120)]:
            row = {feature: 1.0 for feature in FEATURES}
            row.update(timestamp=pd.Timestamp(timestamp), symbol="AAA", close=price)
            rows.append(row)
        events = scheduled_training_events(pd.DataFrame(rows))
        self.assertEqual(len(events), 2)
        self.assertAlmostEqual(events.iloc[0]["scheduled_return_pct"], 20.0)
        self.assertTrue(pd.isna(events.iloc[-1]["scheduled_return_pct"]))
        bins = {feature: [0.0] for feature in FEATURES}
        agent = train_scheduled_agent(events, bins, 2, 5.0, 20)
        self.assertTrue(agent.q_values)

    def test_scheduled_backtest_holds_overnight_and_fills_next_bar(self):
        bins = {feature: [0.0] for feature in FEATURES}
        agent = QLearningAgent(bins)
        agent.q_values["1,1,1,1,0"] = [0.0, 1.0]
        agent.q_values["1,1,1,1,1"] = [1.0, 0.0]
        rows = []
        for timestamp, price in [("2025-01-02T15:55Z", 100),
                                 ("2025-01-02T16:00Z", 100),
                                 ("2025-01-03T15:55Z", 110),
                                 ("2025-01-03T16:00Z", 120)]:
            row = {feature: 1.0 for feature in FEATURES}
            row.update(timestamp=pd.Timestamp(timestamp), symbol="AAA", close=price)
            rows.append(row)
        report = scheduled_backtest(agent, pd.DataFrame(rows), cost_bps=0)
        self.assertEqual(report["entries"], 1)
        self.assertEqual(len(report["trades"]), 1)
        self.assertAlmostEqual(report["return_pct"], 20.0)
        self.assertEqual(report["trades"][0]["holding_hours"], 24.0)
        self.assertAlmostEqual(report["win_rate_pct"], 100.0)
        self.assertEqual(report["profit_factor"], float("inf"))
        self.assertAlmostEqual(report["sharpe_ratio"], 252 ** 0.5 / 2 ** 0.5)

    def test_scheduled_backtest_costs_and_entry_threshold(self):
        bins = {feature: [0.0] for feature in FEATURES}
        agent = QLearningAgent(bins)
        agent.q_values["1,1,1,1,0"] = [0.0, 0.01]
        agent.q_values["1,1,1,1,1"] = [1.0, 0.0]
        rows = []
        for timestamp in ("2025-01-02T15:55Z", "2025-01-02T16:00Z",
                  "2025-01-02T16:05Z"):
            row = {feature: 1.0 for feature in FEATURES}
            row.update(timestamp=pd.Timestamp(timestamp), symbol="AAA", close=100.0)
            rows.append(row)
        bars = pd.DataFrame(rows)
        report = scheduled_backtest(agent, bars, cost_bps=5)
        self.assertEqual(report["entries"], 1)
        self.assertEqual(len(report["trades"]), 1)
        self.assertAlmostEqual(report["return_pct"], -0.09995, places=4)
        self.assertAlmostEqual(report["buy_hold_return_pct"], -0.049975, places=4)
        self.assertAlmostEqual(report["cost_dollars"], 0.09995, places=4)
        filtered = scheduled_backtest(agent, bars, cost_bps=5, min_edge=0.02)
        self.assertEqual(filtered["entries"], 0)
        self.assertEqual(filtered["return_pct"], 0)
        bars["volume_ratio_12"] = 0.5
        volume_filtered = scheduled_backtest(agent, bars, cost_bps=5, min_entry_volume_ratio=1.0)
        self.assertEqual(volume_filtered["entries"], 0)
        bars["volume_ratio_12"] = [1.5, 0.5, 0.5]
        volume_entry = scheduled_backtest(agent, bars, cost_bps=5, min_entry_volume_ratio=1.0)
        self.assertEqual(len(volume_entry["trades"]), 1)
        blocked_market = scheduled_backtest(agent, bars, cost_bps=5, min_market_return_pct=2.0)
        self.assertEqual(blocked_market["entries"], 0)
        bars.loc[1:, "return_12_pct"] = -1.0
        permitted_entry = scheduled_backtest(agent, bars, cost_bps=5, min_market_return_pct=0.0)
        self.assertEqual(len(permitted_entry["trades"]), 1)

    def test_scheduled_backtest_reports_net_trade_and_exposure_metrics(self):
        bins = {feature: [0.0] for feature in FEATURES}
        agent = QLearningAgent(bins)
        agent.q_values["1,1,1,1,0"] = [0.0, 1.0]
        agent.q_values["1,1,1,1,1"] = [1.0, 0.0]
        rows = []
        for timestamp in ("2025-01-02T15:55Z", "2025-01-02T16:00Z",
                          "2025-01-02T16:05Z"):
            row = {feature: 1.0 for feature in FEATURES}
            row.update(timestamp=pd.Timestamp(timestamp), symbol="AAA", close=100.0)
            rows.append(row)
        report = scheduled_backtest(agent, pd.DataFrame(rows), cost_bps=5)
        self.assertEqual(report["completed_trades"], 1)
        self.assertEqual(report["win_rate_pct"], 0.0)
        self.assertEqual(report["profit_factor"], 0.0)
        self.assertAlmostEqual(report["exposure_pct"], 100 / 3)
        self.assertAlmostEqual(report["annualized_return_pct"],
                               ((1 + report["return_pct"] / 100) ** 252 - 1) * 100)
        self.assertEqual(report["sharpe_ratio"], 0.0)

    def test_scheduled_backtest_skips_market_close_and_missing_fill_bar(self):
        bins = {feature: [0.0] for feature in FEATURES}
        agent = QLearningAgent(bins)
        agent.q_values["1,1,1,1,0"] = [0.0, 1.0]
        rows = []
        for timestamp in ("2025-11-28T15:55Z", "2025-11-28T16:05Z",
                  "2025-11-28T17:55Z"):
            row = {feature: 1.0 for feature in FEATURES}
            row.update(timestamp=pd.Timestamp(timestamp), symbol="AAA", close=100.0)
            rows.append(row)
        report = scheduled_backtest(agent, pd.DataFrame(rows), cost_bps=0)
        self.assertEqual(report["entries"], 0)
        self.assertEqual(report["decisions"], 2)

    def test_load_symbols_file_normalizes_and_deduplicates(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "universe.json"
            path.write_text(json.dumps({"symbols": ["aapl", " MSFT ", "AAPL"]}))

            self.assertEqual(load_symbols_file(path), ["AAPL", "MSFT"])

    def test_limit_session_history_keeps_latest_sessions(self):
        samples = pd.DataFrame({"session_date": [1, 1, 2, 2, 3, 3]})

        self.assertEqual(
            limit_session_history(samples, 2)["session_date"].unique().tolist(),
            [2, 3],
        )
        self.assertEqual(len(limit_session_history(samples, None)), len(samples))

    def test_prepare_bars_creates_consecutive_feature_windows(self):
        prepared = prepare_bars(make_bars())

        self.assertFalse(prepared.empty)
        self.assertTrue(prepared[FEATURES].notna().all().all())
        self.assertTrue(prepared["next_return_pct"].notna().all())
        self.assertTrue(prepared["next_bar_valid"].all())

    def test_live_features_keep_latest_bar_without_a_future_return(self):
        bars = make_bars()

        prepared = prepare_bars(bars, require_next=False)

        self.assertEqual(prepared.iloc[-1]["timestamp"], bars.iloc[-1]["ts_utc"])
        self.assertTrue(pd.isna(prepared.iloc[-1]["next_return_pct"]))

    def test_prepare_bars_excludes_gaps(self):
        bars = make_bars()
        missing_timestamp = bars.iloc[20]["ts_utc"]
        bars = bars.drop(index=20).reset_index(drop=True)

        prepared = prepare_bars(bars)
        after_gap = prepared.loc[prepared["timestamp"] > missing_timestamp]

        self.assertEqual(after_gap["timestamp"].min(), bars.iloc[32]["ts_utc"])

    def test_features_do_not_change_when_future_bars_change(self):
        bars = make_bars()
        original = prepare_bars(bars, require_next=False)
        altered = bars.copy()
        altered.loc[30:, "close"] *= 2
        altered.loc[30:, "high"] *= 2
        altered.loc[30:, "low"] *= 2
        changed = prepare_bars(altered, require_next=False)
        cutoff = bars.iloc[30]["ts_utc"]
        pd.testing.assert_frame_equal(
            original.loc[original["timestamp"] < cutoff, ["timestamp", *FEATURES]].reset_index(drop=True),
            changed.loc[changed["timestamp"] < cutoff, ["timestamp", *FEATURES]].reset_index(drop=True),
        )

    def test_training_and_backtest_produce_finite_metrics(self):
        prepared = prepare_bars(make_bars())
        bins = fit_feature_bins(prepared)
        agent = train_agent(prepared, bins, episodes=4, seed=7)
        report = backtest(agent, prepared)

        self.assertTrue(agent.q_values)
        self.assertTrue(pd.notna(report["agent_return_pct"]))
        self.assertGreaterEqual(report["trades"], 0)

    def test_pooled_backtest_aggregates_simultaneous_symbols_as_a_portfolio(self):
        bins = {feature: [0.0, 1.0, 2.0, 3.0] for feature in FEATURES}
        agent = QLearningAgent(bins)
        timestamp = pd.Timestamp("2025-01-02T15:00:00Z")
        rows = []
        for symbol, feature_value, next_return in (
            ("AAA", 1.0, 10.0),
            ("BBB", 1.5, 20.0),
        ):
            row = {feature: feature_value for feature in FEATURES}
            row.update(
                symbol=symbol,
                session_date=timestamp.date(),
                timestamp=timestamp,
                next_return_pct=next_return,
            )
            agent.q_values[state_key(pd.Series(row), 0, bins)] = [0.0, 1.0]
            rows.append(row)

        report = backtest(agent, pd.DataFrame(rows))

        self.assertAlmostEqual(report["agent_return_pct"], 14.893, places=3)
        self.assertAlmostEqual(report["buy_hold_return_pct"], 15.0, places=6)
        self.assertEqual(report["entries"], 2)
        self.assertEqual(report["exits"], 2)

        limited_report = backtest(agent, pd.DataFrame(rows), max_positions=1)

        self.assertAlmostEqual(limited_report["agent_return_pct"], 9.895, places=3)
        self.assertEqual(limited_report["entries"], 1)

        random_report = backtest(RandomPolicy(17), pd.DataFrame(rows))
        self.assertTrue(pd.notna(random_report["agent_return_pct"]))
        self.assertGreaterEqual(random_report["trades"], 0)

    def test_entry_bonus_only_changes_training_entry_reward(self):
        entry_without_bonus = training_reward(0, 1, 0.0, 5.0, 0.0, False)
        entry_with_bonus = training_reward(0, 1, 0.0, 5.0, 2.0, False)
        hold_with_bonus = training_reward(1, 1, 0.0, 5.0, 2.0, False)
        exit_with_bonus = training_reward(1, 0, 0.0, 5.0, 2.0, False)

        self.assertAlmostEqual(entry_without_bonus, -0.05)
        self.assertAlmostEqual(entry_with_bonus, -0.03)
        self.assertEqual(hold_with_bonus, 0.0)
        self.assertAlmostEqual(exit_with_bonus, -0.05)

    def test_training_reports_progress_at_intervals_and_completion(self):
        prepared = prepare_bars(make_bars())
        bins = fit_feature_bins(prepared)
        progress = []

        train_agent(
            prepared,
            bins,
            episodes=21,
            seed=7,
            progress_callback=lambda completed, total, epsilon: progress.append(
                (completed, total, epsilon)
            ),
        )

        self.assertEqual([item[0] for item in progress], [2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 21])
        self.assertTrue(all(item[1] == 21 for item in progress))
        self.assertAlmostEqual(progress[-1][2], 0.05)

    def test_backtest_reports_round_trips_and_net_trade_outcomes(self):
        bins = {
            feature: [value + 0.5 for value in range(7)]
            for feature in FEATURES
        }
        agent = QLearningAgent(bins)
        actions = [1, 1, 0, 0, 0, 1, 1, 0]
        returns = [3.0, 2.0, 0.0, 0.0, 0.0, -1.0, -1.0, 0.0]
        dates = [pd.Timestamp("2025-01-02").date()] * 4
        dates += [pd.Timestamp("2025-01-03").date()] * 4
        rows = []
        for index, (action, next_return) in enumerate(zip(actions, returns)):
            row = {feature: index + 0.1 for feature in FEATURES}
            row.update(session_date=dates[index], next_return_pct=next_return)
            rows.append(row)
            for position in (0, 1):
                key = state_key(pd.Series(row), position, bins)
                agent.q_values[key] = [1.0, 0.0] if action == 0 else [0.0, 1.0]

        report = backtest(agent, pd.DataFrame(rows), transaction_cost_bps=5.0)

        self.assertEqual(report["trades"], 2)
        self.assertEqual(report["entries"], 2)
        self.assertEqual(report["exits"], 2)
        self.assertEqual(report["winning_trades"], 1)
        self.assertEqual(report["losing_trades"], 1)
        self.assertEqual(report["breakeven_trades"], 0)
        self.assertEqual(report["daily_trade_counts"], [1, 1])
        self.assertGreater(report["agent_return_pct"], 0)
        self.assertEqual(report["exposure_pct"], 50.0)
        self.assertNotEqual(report["sharpe_ratio"], 0.0)

    def test_backtest_trade_return_includes_ordinary_exit_cost(self):
        bins = {feature: [0.0] for feature in FEATURES}
        agent = QLearningAgent(bins)
        agent.q_values["1,1,1,1,0"] = [0.0, 1.0]
        agent.q_values["1,1,1,1,1"] = [1.0, 0.0]
        rows = []
        for _ in range(2):
            row = {feature: 1.0 for feature in FEATURES}
            row.update(session_date=pd.Timestamp("2025-01-02").date(), next_return_pct=0.0)
            rows.append(row)
        report = backtest(agent, pd.DataFrame(rows), transaction_cost_bps=5)
        self.assertAlmostEqual(report["trade_records"][0]["trade_return_pct"],
                               report["agent_return_pct"])
        self.assertEqual(report["losing_trades"], 1)

    def test_random_policy_baseline_is_seeded_and_has_backtest_metrics(self):
        prepared = prepare_bars(make_bars())
        first = backtest(RandomPolicy(11), prepared)
        second = backtest(RandomPolicy(11), prepared)

        self.assertEqual(first["agent_return_pct"], second["agent_return_pct"])
        self.assertIn("sharpe_ratio", first)
        self.assertIn("trades", first)

    def test_trial_log_appends_rows_with_one_header(self):
        trial = {field: "" for field in TRIAL_LOG_FIELDS}
        trial.update(symbol="AAPL", episodes=200, agent_return_pct=1.25)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "logs" / "trials.csv"

            append_trial_log(path, trial)
            append_trial_log(path, trial)

            with path.open(newline="", encoding="utf-8") as log_file:
                rows = list(csv.DictReader(log_file))

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["symbol"], "AAPL")
        self.assertEqual(rows[1]["agent_return_pct"], "1.25")

    def test_run_trial_writes_incremental_log_and_model(self):
        samples = prepare_bars(make_bars())
        bins = fit_feature_bins(samples)
        args = Namespace(
            model=Path("unused-default-model.json"),
            symbol="AAPL",
            episodes=2,
            epsilon_start=1.0,
            epsilon_end=0.05,
            entry_bonus_bps=1.0,
            cost_bps=5.0,
            seed=10,
        )

        with TemporaryDirectory() as directory:
            run_directory = create_run_directory(Path(directory))
            trial_csv = run_directory / "trials.csv"
            run_trial(
                trial_number=1,
                total_trials=2,
                run_directory=run_directory,
                training_data=samples,
                test_data=samples,
                bins=bins,
                args=args,
                trial_log_path=trial_csv,
            )

            log_path = run_directory / "trial_0001" / "train.log"
            model_path = run_directory / "trial_0001" / "q_learning_model.json"
            with trial_csv.open(newline="", encoding="utf-8") as log_file:
                rows = list(csv.DictReader(log_file))

            self.assertTrue(log_path.is_file())
            self.assertIn("Training progress: episode 2/2", log_path.read_text())
            self.assertTrue(model_path.is_file())
            training_metadata = json.loads(model_path.read_text())["training"]
            self.assertLessEqual(training_metadata["started_at_utc"], training_metadata["finished_at_utc"])
            self.assertEqual(training_metadata["mode"], "per_bar_session")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["compute_device"], "cpu")
            self.assertEqual(rows[0]["entry_bonus_bps"], "1.0")

    def test_model_round_trip_preserves_q_values(self):
        bins = {feature: [0.0, 1.0, 2.0, 3.0] for feature in FEATURES}
        agent = QLearningAgent(bins)
        key = state_key(pd.Series({feature: 1.5 for feature in FEATURES}), 0, bins)
        agent.q_values[key] = [0.25, 0.75]

        with TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            agent.save(path, "AAPL", 5.0)
            restored, metadata = QLearningAgent.load(path)

        self.assertEqual(restored.q_values[key], [0.25, 0.75])
        self.assertEqual(metadata["symbol"], "AAPL")

    def test_saving_model_archives_previous_model(self):
        bins = {feature: [0.0, 1.0, 2.0, 3.0] for feature in FEATURES}
        agent = QLearningAgent(bins)

        with TemporaryDirectory() as directory:
            path = Path(directory) / "q_learning_model.json"
            agent.save(path, "AAPL", 5.0)
            agent.q_values["new-state"] = [0.25, 0.75]
            agent.save(path, "AAPL", 5.0)

            archive_directory = Path(directory) / "q_learning_model_archive"
            archives = list(archive_directory.glob("q_learning_model_*.json"))

        self.assertEqual(len(archives), 1)

    def test_create_trial_visualizations_exports_charts_and_tables(self):
        bins = fit_feature_bins(prepare_bars(make_bars()))
        agent = train_agent(prepare_bars(make_bars()), bins, episodes=4, seed=7)

        with TemporaryDirectory() as directory:
            run_directory = create_run_directory(Path(directory))
            create_trial_visualizations(agent, run_directory, bins)

            for file in run_directory.glob("*.html"):
                self.assertTrue(file.is_file())
            for file in run_directory.glob("*.csv"):
                self.assertTrue(file.is_file())

    def test_visualizations_are_saved_with_detailed_backtest_records(self):
        prepared = prepare_bars(make_bars())
        bins = fit_feature_bins(prepared)
        agent = train_agent(prepared, bins, episodes=4, seed=7)
        report = backtest(agent, prepared)
        random_report = backtest(RandomPolicy(17), prepared)

        self.assertIn("bar_records", report)
        self.assertIn("daily_records", report)
        self.assertIn("trade_records", report)
        self.assertIn("drawdown_records", report)

        trial = {
            "trial_number": 1,
            "symbol": "AAPL",
            "agent_return_pct": report["agent_return_pct"],
            "sharpe_ratio": report["sharpe_ratio"],
        }
        with TemporaryDirectory() as directory:
            visual_paths = create_trial_visualizations(
                Path(directory), report, random_report, trial
            )

            self.assertTrue(visual_paths)
            self.assertTrue(all(path.is_file() for path in visual_paths))

    def test_new_models_are_not_paper_ready_by_default(self):
        bins = {feature: [0.0, 1.0, 2.0, 3.0] for feature in FEATURES}
        agent = QLearningAgent(bins)

        with TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            agent.save(path, "AAPL", 5.0)
            _, metadata = QLearningAgent.load(path)

        self.assertFalse(metadata["paper_ready"])
        self.assertEqual(metadata["state_count"], len(agent.q_values))
        self.assertGreaterEqual(metadata["long_preferred_state_count"], 0)

    def test_prepare_bars_creates_volume_ratio_feature(self):
        prepared = prepare_bars(make_bars(40))

        self.assertIn("volume_ratio_12", prepared.columns)
        self.assertTrue(prepared["volume_ratio_12"].notna().all())

    def test_prepare_bars_creates_trend_and_range_features(self):
        prepared = prepare_bars(make_bars(40))

        self.assertIn("sma_distance_12_pct", prepared.columns)
        self.assertIn("range_position_12_pct", prepared.columns)
        self.assertTrue(prepared["sma_distance_12_pct"].notna().all())
        self.assertTrue(prepared["range_position_12_pct"].between(0, 100).all())


if __name__ == "__main__":
    unittest.main()
