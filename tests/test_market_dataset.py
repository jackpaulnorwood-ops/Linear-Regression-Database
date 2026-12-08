import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from experiments.market_dataset import (
    BAR_COLUMNS, add_fold, build_dataset, read_snapshot, session_grid, write_snapshot,
)


def bars():
    rows = []
    for timestamp, close in (("2025-01-02T14:30:00+00:00", 100.0),
                             ("2025-01-02T14:35:00+00:00", 101.0),
                             ("2025-01-02T14:45:00+00:00", 102.0),
                             ("2025-01-02T14:50:00+00:00", 103.0)):
        rows.append(("AAPL", timestamp, close, close, close, close, 100,
                     "derived_1m_to_5m", 1, 5, "sip", "raw"))
    return pd.DataFrame(rows, columns=BAR_COLUMNS)


class MarketDatasetTests(unittest.TestCase):
    def test_calendar_handles_early_close_and_dst(self):
        early = session_grid(["AAPL"], "2025-11-28", "2025-11-29")
        self.assertEqual(len(early), 42)
        self.assertEqual(early.iloc[-1]["bar_start"], pd.Timestamp("2025-11-28T17:55Z"))
        dst = session_grid(["AAPL"], "2025-03-07", "2025-03-11")
        opening = dst.groupby("session_date")["bar_start"].min()
        self.assertEqual(opening["2025-03-07"], pd.Timestamp("2025-03-07T14:30Z"))
        self.assertEqual(opening["2025-03-10"], pd.Timestamp("2025-03-10T13:30Z"))

    def test_missing_slots_and_features_do_not_depend_on_future(self):
        full = build_dataset(bars(), ["AAPL"], "2025-01-02", "2025-01-03")
        partial = build_dataset(bars().iloc[:2], ["AAPL"], "2025-01-02", "2025-01-03")
        self.assertEqual(len(full), 78)
        self.assertEqual(full["bar_observed"].sum(), 4)
        self.assertEqual(full["feature_ready"].iloc[:2].tolist(),
                         partial["feature_ready"].iloc[:2].tolist())
        self.assertAlmostEqual(full.iloc[1]["return_1_pct"], 1.0)
        self.assertFalse(full.iloc[2]["bar_observed"])
        self.assertFalse(full.iloc[3]["feature_ready"])
        self.assertEqual(full.iloc[0]["label_status_15m"], "observed")
        self.assertAlmostEqual(full.iloc[0]["return_15m_pct"], 2.0)
        self.assertEqual(full.iloc[3]["label_status_15m"], "missing_target_bar")
        self.assertEqual(full.iloc[-1]["label_status_15m"], "missing_decision_bar")

    def test_missing_target_and_early_close_are_censored(self):
        early_bar = bars().iloc[:1].copy()
        early_bar.loc[early_bar.index[0], "ts_utc"] = "2025-11-28T17:55:00+00:00"
        result = build_dataset(early_bar, ["AAPL"], "2025-11-28", "2025-11-29")
        self.assertEqual(result.iloc[-1]["label_status_15m"], "outside_session")
        self.assertTrue(pd.isna(result.iloc[-1]["return_15m_pct"]))

    def test_labels_at_or_after_fold_boundary_are_purged(self):
        data = build_dataset(bars(), ["AAPL"], "2025-01-02", "2025-01-03")
        fold = add_fold(data, "2025-01-02T14:55:00Z", "2025-01-03T00:00:00Z")
        self.assertEqual(fold.iloc[1]["fold_period"], "train")
        self.assertFalse(fold.iloc[1]["train_eligible_15m"])
        self.assertFalse(fold.iloc[3]["train_eligible_15m"])
        later = add_fold(data, "2025-01-02T15:00:00Z", "2025-01-03T00:00:00Z")
        self.assertTrue(later.iloc[1]["train_eligible_15m"])
        with self.assertRaises(ValueError):
            add_fold(data, "2025-01-02", "2025-01-03")

    def test_invalid_bars_and_noncanonical_timestamps_are_explicit(self):
        source = bars()
        source.loc[1, "volume"] = 0
        data = build_dataset(source, ["AAPL"], "2025-01-02", "2025-01-03")
        self.assertTrue(data.iloc[1]["bar_observed"])
        self.assertFalse(data.iloc[1]["bar_valid"])
        self.assertEqual(data.iloc[1]["label_status_15m"], "invalid_decision_bar")
        source.loc[0, "ts_utc"] = "2025-01-02T14:30:00Z"
        with self.assertRaisesRegex(ValueError, "noncanonical"):
            build_dataset(source, ["AAPL"], "2025-01-02", "2025-01-03")

    def test_entirely_absent_symbol_is_preserved(self):
        data = build_dataset(pd.DataFrame(columns=BAR_COLUMNS), ["AAPL"],
                             "2025-01-02", "2025-01-03")
        self.assertEqual(len(data), 78)
        self.assertFalse(data["bar_observed"].any())
        self.assertTrue(data["observation_status"].eq("missing_unknown_cause").all())
        self.assertTrue(data["label_status_15m"].eq("missing_decision_bar").all())

    def test_read_snapshot_is_consistent_across_concurrent_wal_updates(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "source.sqlite"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE bars_5m (symbol TEXT, ts_utc TEXT, open REAL, "
                           "high REAL, low REAL, close REAL, volume REAL, source TEXT, "
                           "source_pri INTEGER, n_1m INTEGER, feed TEXT, adjustment TEXT)")
                rows = bars().iloc[:1].copy()
                rows2 = rows.copy()
                rows2["symbol"] = "MSFT"
                db.executemany("INSERT INTO bars_5m VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                               list(pd.concat([rows, rows2]).itertuples(index=False, name=None)))
                db.commit()
                real_read = pd.read_sql_query
                calls = []

                def read_and_update(*args, **kwargs):
                    frame = real_read(*args, **kwargs)
                    calls.append(1)
                    if len(calls) == 1:
                        db.execute("UPDATE bars_5m SET close=999 WHERE symbol='MSFT'")
                        db.commit()
                    return frame

                with patch("experiments.market_dataset.pd.read_sql_query", side_effect=read_and_update):
                    snapshot = read_snapshot(path, ["AAPL", "MSFT"], "2025-01-02", "2025-01-03")
                self.assertEqual(snapshot.loc[snapshot.symbol == "MSFT", "close"].iloc[0], 100)
                self.assertEqual(db.execute("SELECT close FROM bars_5m WHERE symbol='MSFT'").fetchone()[0], 999)

    def test_noncanonical_source_timestamp_cannot_be_silently_excluded(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "source.sqlite"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE bars_5m (symbol TEXT, ts_utc TEXT)")
                db.execute("INSERT INTO bars_5m VALUES (?, ?)",
                           ("AAPL", "2025-01-02 14:30:00+00:00"))
            with self.assertRaisesRegex(ValueError, "Noncanonical source timestamp"):
                read_snapshot(path, ["AAPL"], "2025-01-02", "2025-01-03")

    def test_snapshot_is_reproducible_and_never_overwrites(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            db_path, output = root / "source.sqlite", root / "output"
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute("CREATE TABLE bars_5m (symbol TEXT, ts_utc TEXT, open REAL, "
                           "high REAL, low REAL, close REAL, volume REAL, source TEXT, "
                           "source_pri INTEGER, n_1m INTEGER, feed TEXT, adjustment TEXT)")
                db.executemany("INSERT INTO bars_5m VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                               list(bars().itertuples(index=False, name=None)))
            manifest = write_snapshot(db_path, output, ["AAPL"], "2025-01-02", "2025-01-03")
            self.assertEqual(manifest["raw_rows"], 4)
            self.assertEqual(manifest["counts"]["AAPL"]["scheduled_slots"], 78)
            self.assertEqual(pd.read_csv(output / "raw_bars.csv")["feed"].tolist(), ["sip"] * 4)
            self.assertEqual(len(pd.read_csv(output / "dataset.csv")), 78)
            repeated = write_snapshot(db_path, root / "second", ["AAPL"],
                                      "2025-01-02", "2025-01-03")
            self.assertEqual(repeated["sha256"], manifest["sha256"])
            with self.assertRaises(FileExistsError):
                write_snapshot(db_path, output, ["AAPL"], "2025-01-02", "2025-01-03")
            self.assertTrue((output / "manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
