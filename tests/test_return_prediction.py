import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from experiments.return_prediction import (
    FEATURE_SETS, attach_labels, build_candidates, scores, split_fold, write_datasets,
)


def bars():
    rows = []
    for timestamp, price in (("2025-01-02T15:00Z", 100), ("2025-01-02T15:05Z", 101),
                             ("2025-01-02T15:20Z", 102), ("2025-01-02T15:25Z", 103)):
        row = {feature: 1.0 for feature in FEATURE_SETS["extended"]}
        row.update(symbol="AAPL", timestamp=pd.Timestamp(timestamp), close=price,
                   session_date=pd.Timestamp(timestamp).date(), decision_minute=600,
                   trend_390_pct=0.0)
        rows.append(row)
    return pd.DataFrame(rows)


class ReturnPredictionTests(unittest.TestCase):
    def test_candidates_depend_only_on_current_data(self):
        source = bars()
        original = build_candidates(source.iloc[:2], 15)
        extended = build_candidates(source, 15)
        self.assertEqual(original["timestamp"].tolist(), extended["timestamp"].iloc[:2].tolist())
        self.assertEqual(len(original), 2)

    def test_missing_horizon_bar_is_delayed_not_dropped(self):
        source = bars()
        candidates = build_candidates(source, 15)
        labeled = attach_labels(candidates, source)
        first = labeled.loc[labeled["timestamp"] == pd.Timestamp("2025-01-02T15:00Z")].iloc[0]
        self.assertEqual(len(labeled), len(candidates))
        self.assertEqual(first["label_delay_minutes"], 5)
        self.assertAlmostEqual(first["target_pct"], 2.0)
        self.assertEqual(labeled["label_time"].isna().sum(), 2)

    def test_purge_and_censor_are_explicit(self):
        data = pd.DataFrame({
            "symbol": ["AAPL"] * 4,
            "timestamp": pd.to_datetime(["2025-01-01T15:00Z", "2025-01-01T23:50Z",
                                          "2025-01-02T15:00Z", "2025-01-02T16:00Z"]),
            "label_time": pd.to_datetime(["2025-01-01T15:15Z", "2025-01-02T00:05Z",
                                           "2025-01-02T15:15Z", None]),
            "label_delay_minutes": [0.0, 0.0, 0.0, np.nan],
        })
        train, validation, coverage = split_fold(data, "2025-01-02", "2025-01-03")
        self.assertEqual(len(train), 1)
        self.assertEqual(len(validation), 2)
        self.assertEqual(validation["outcome_observed"].tolist(), [True, False])
        self.assertEqual(coverage["training_censored_or_purged"], 1)
        self.assertEqual(coverage["validation_candidates"], 2)
        self.assertEqual(coverage["validation_censored"], 1)

    def test_logistic_probabilities_are_not_return_predictions(self):
        report = scores([1.0, -1.0], [0.8, 0.2], classification=True)
        self.assertEqual(report["directional_accuracy"], 1.0)
        self.assertIsNone(report["mse"])
        self.assertAlmostEqual(report["brier"], 0.04)

    def test_export_retains_unavailable_labels(self):
        with TemporaryDirectory() as directory:
            write_datasets(bars(), Path(directory))
            dataset = pd.read_csv(Path(directory) / "candidates_15min.csv")
        self.assertEqual(len(dataset), 4)
        self.assertEqual(dataset["target_pct"].isna().sum(), 2)


if __name__ == "__main__":
    unittest.main()
