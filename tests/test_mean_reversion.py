import unittest

import pandas as pd

from experiments.mean_reversion import SIGNAL_FEATURES, entry_signal, fit_thresholds, replay_symbol
from q_learning import FEATURES, QLearningAgent


def fixture():
    rows = []
    for timestamp, price in (("2025-01-02T16:00Z", 100), ("2025-01-02T16:10Z", 95),
                             ("2025-01-02T16:20Z", 96), ("2025-01-02T16:35Z", 97)):
        rows.append({
            "timestamp": pd.Timestamp(timestamp), "session_date": pd.Timestamp(timestamp).date(),
            "decision_minute": 660, "symbol": "AAPL", "close": price,
            "return_1_pct": -1.0, "return_3_pct": -1.0, "return_12_pct": -1.0,
            "volatility_12_pct": 0.1, "sma_distance_12_pct": -1.0,
            "range_position_12_pct": 1.0, "trend_390_pct": 2.0,
        })
    return pd.DataFrame(rows)


def thresholds():
    return {"AAPL": {**{f: {"low": 10.0 if f == "range_position_12_pct" else -0.5,
                            "high": 1.0} for f in SIGNAL_FEATURES},
                     "volatility_12_pct": {"high": 0.2}}}


class CausalReplayTests(unittest.TestCase):
    def test_decision_is_unchanged_by_future_availability(self):
        data = fixture()
        short = replay_symbol(data.iloc[:1], "return_12_pct", 1, 5, thresholds())
        full = replay_symbol(data, "return_12_pct", 1, 5, thresholds())
        self.assertEqual(short["signals"][0], full["signals"][0])
        self.assertTrue(short["pending_order"])
        self.assertFalse(short["trades"])

    def test_missing_entry_and_exit_bars_are_delayed_not_dropped(self):
        result = replay_symbol(fixture(), "return_12_pct", 1, 5, thresholds())
        trade = result["trades"][0]
        self.assertEqual(trade["entry_delay_minutes"], 10)
        self.assertEqual(trade["exit_delay_minutes"], 15)
        self.assertEqual(trade["exit_trigger_delay_minutes"], 5)
        self.assertEqual(trade["entry_price"], 95)
        expected = (97 / 95) * (1 - 0.0005) / (1 + 0.0005) - 1
        self.assertAlmostEqual(trade["net_return_pct"], expected * 100)

    def test_only_large_negative_moves_are_reversal_signals(self):
        row = next(fixture().itertuples(index=False))
        self.assertTrue(entry_signal(row, "return_12_pct", thresholds()))
        small = row._replace(return_12_pct=-0.1)
        upward = row._replace(return_12_pct=1.5)
        self.assertFalse(entry_signal(small, "return_12_pct", thresholds()))
        self.assertFalse(entry_signal(upward, "return_12_pct", thresholds()))
        self.assertTrue(entry_signal(upward, "momentum", thresholds()))

    def test_thresholds_use_supplied_training_data_only(self):
        data = pd.concat([fixture().assign(symbol=s) for s in ("AAPL", "MSFT", "SPY")])
        actual = fit_thresholds(data)
        self.assertEqual(actual["AAPL"]["return_12_pct"]["low"], -1.0)
        self.assertEqual(actual["MSFT"]["volatility_12_pct"]["high"], 0.1)

    def test_scheduled_q_uses_position_state_for_adaptive_exit(self):
        data = fixture()
        data["timestamp"] = pd.to_datetime([
            "2025-01-02T16:00Z", "2025-01-02T16:10Z",
            "2025-01-02T17:55Z", "2025-01-02T18:00Z",
        ])
        agent = QLearningAgent({feature: [0.0] for feature in FEATURES})
        agent.q_values["0,0,0,1,0"] = [0.0, 1.0]
        agent.q_values["0,0,0,1,1"] = [1.0, 0.0]
        result = replay_symbol(data, "q_adaptive", 12, 5, thresholds(), agent)
        self.assertEqual(len(result["trades"]), 1)
        self.assertEqual(result["trades"][0]["entry_time"], pd.Timestamp("2025-01-02T16:15Z"))
        self.assertEqual(result["trades"][0]["exit_time"], pd.Timestamp("2025-01-02T18:05Z"))


if __name__ == "__main__":
    unittest.main()
