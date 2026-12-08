import unittest

import numpy as np
import pandas as pd

from experiments.feature_signal import add_regimes, make_samples, metrics
from q_learning import prepare_bars


def bars():
    times = pd.date_range("2025-01-02T14:30Z", periods=40, freq="5min")
    close = np.arange(100.0, 140.0)
    return pd.DataFrame({
        "symbol": "AAPL", "ts_utc": times, "close": close,
        "high": close + 1, "low": close - 1, "volume": 1000.0,
    })


class FeatureSignalTests(unittest.TestCase):
    def test_future_close_fills_horizon_and_nonoverlap(self):
        data = prepare_bars(bars(), require_next=False)
        samples = make_samples(data, 3)
        first = samples.iloc[0]
        prices = bars().set_index("ts_utc")["close"]
        self.assertEqual(first["entry_timestamp"], first["timestamp"] + pd.Timedelta(minutes=5))
        self.assertEqual(first["exit_timestamp"], first["timestamp"] + pd.Timedelta(minutes=20))
        self.assertAlmostEqual(first["target_pct"],
                               (prices[first["exit_timestamp"]] / prices[first["entry_timestamp"]] - 1) * 100)
        self.assertTrue((samples["timestamp"].iloc[1:].reset_index(drop=True)
                         >= samples["exit_timestamp"].iloc[:-1].reset_index(drop=True)).all())

    def test_missing_bar_cannot_be_bridged(self):
        source = bars().drop(index=19).reset_index(drop=True)
        samples = make_samples(prepare_bars(source, require_next=False), 3)
        gap = pd.Timestamp("2025-01-02T16:05Z")
        self.assertFalse(((samples["timestamp"] < gap) & (samples["exit_timestamp"] > gap)).any())

    def test_costed_returns_reserve_other_symbol_sleeves_as_cash(self):
        date = pd.Timestamp("2025-01-02").date()
        samples = pd.DataFrame({"session_date": [date], "symbol": ["AAPL"], "target_pct": [0.0]})
        report = metrics(samples, [True], 5, [date], 1, 3)
        expected_trade = (1 - 0.0005) / (1 + 0.0005) - 1
        self.assertAlmostEqual(report["return_pct"], expected_trade / 3 * 100)
        self.assertEqual(report["trades"], 1)
        self.assertAlmostEqual(report["exposure_pct"], 100 / 3)

    def test_regime_uses_only_previous_sessions(self):
        dates = pd.bdate_range("2025-01-01", periods=25, tz="UTC")
        data = pd.DataFrame({"symbol": "AAPL", "timestamp": dates,
                             "session_date": dates.date, "close": np.arange(100., 125.)})
        before = add_regimes(data)
        modified = data.copy()
        modified.loc[24, "close"] = 10000
        after = add_regimes(modified)
        self.assertEqual(before.loc[24, "prior_trend_pct"], after.loc[24, "prior_trend_pct"])
        self.assertEqual(before.loc[24, "prior_volatility_pct"], after.loc[24, "prior_volatility_pct"])


if __name__ == "__main__":
    unittest.main()
