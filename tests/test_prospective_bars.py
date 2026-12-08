import asyncio
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import msgpack

from experiments.prospective_bars import (
    SYMBOLS, collect, coverage, observations_as_of, open_store, record_observation, start_run,
)


def stamp(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def bar(symbol="MSFT", timestamp="2025-01-02T14:31:00Z", **changes):
    payload = {"T": "b", "S": symbol, "t": timestamp, "o": 100.0,
               "h": 102.0, "l": 99.0, "c": 101.0, "v": 500, "n": 10, "vw": 100.5}
    payload.update(changes)
    return payload


class ProspectiveBarsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name) / "research.sqlite"
        self.db = open_store(self.path)
        self.run_id = start_run(self.db, stamp("2025-01-02T14:30:00Z"))
        self.db.execute("UPDATE runs SET subscribed_utc=?,status='subscribed' WHERE id=?",
                        ("2025-01-02T14:30:30.000000+00:00", self.run_id))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def record(self, payload, received="2025-01-02T14:32:01Z", **kwargs):
        return record_observation(self.db, payload, stamp(received), run_id=self.run_id, **kwargs)

    def test_duplicates_and_revisions_are_all_preserved(self):
        first = self.record(bar())
        duplicate = self.record(bar(T="u"), "2025-01-02T14:32:30Z")
        revised = self.record(bar(T="u", c=101.5), "2025-01-02T14:33:00Z")
        reverted = self.record(bar(T="u"), "2025-01-02T14:33:30Z")
        rows = self.db.execute("SELECT id,relation,previous_id,duplicate_of,close,valid "
                               "FROM observations ORDER BY id").fetchall()
        self.assertEqual(rows, [(first, "first", None, None, 101, 1),
                                (duplicate, "duplicate", first, first, 101, 1),
                                (revised, "revision", duplicate, None, 101.5, 1),
                                (reverted, "revision", revised, first, 101, 1)])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            self.db.execute("UPDATE observations SET close=0 WHERE id=?", (first,))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            self.db.execute("DELETE FROM observations WHERE id=?", (first,))

    def test_raw_provenance_and_historical_origin(self):
        first = self.record(bar())
        with self.assertLogs("experiments.prospective_bars", level="WARNING"):
            historical = record_observation(
                self.db, bar(), stamp("2026-01-01T10:00:00Z"), feed="sip",
                adjustment="raw", origin="historical_backfill", collection_method="historical_import")
        rows = self.db.execute(
            "SELECT id,bar_start_utc,bar_end_utc,received_utc,provider,feed,adjustment,"
            "collection_method,origin,quality_issues,payload_json FROM observations ORDER BY id"
        ).fetchall()
        self.assertEqual(rows[0][:9], (
            first, "2025-01-02T14:31:00.000000+00:00", "2025-01-02T14:32:00.000000+00:00",
            "2025-01-02T14:32:01.000000+00:00", "alpaca", "iex", "not_provided",
            "alpaca_websocket", "prospective_stream"))
        self.assertEqual(rows[1][0], historical)
        self.assertEqual(rows[1][5:9], ("sip", "raw", "historical_import", "historical_backfill"))
        self.assertIn("multiple_feeds_for_interval", json.loads(rows[1][9]))
        self.assertEqual(json.loads(rows[0][-1]), bar())
        with self.assertRaisesRegex(ValueError, "actual collection method"):
            self.record(bar(), origin="historical_backfill")

    def test_as_of_excludes_future_revisions_and_historical_backfills(self):
        first = self.record(bar())
        updated = self.record(bar(T="u", c=101.5), "2025-01-02T14:33:00Z")
        record_observation(self.db, bar(c=102.0), stamp("2025-01-02T14:32:15Z"),
                           feed="iex", origin="historical_backfill",
                           collection_method="historical_import")
        before = observations_as_of(self.db, stamp("2025-01-02T14:32:30Z"))
        after = observations_as_of(self.db, stamp("2025-01-02T14:33:00Z"))
        self.assertEqual([(r["id"], r["close"]) for r in before], [(first, 101.0)])
        self.assertEqual([(r["id"], r["close"]) for r in after], [(updated, 101.5)])
        with self.assertRaises(ValueError):
            observations_as_of(self.db, "2025-01-02 14:33:00")

    def test_clock_regression_is_flagged_and_blocks_as_of(self):
        self.record(bar(), "2025-01-02T14:33:00Z")
        with self.assertLogs("experiments.prospective_bars", level="WARNING"):
            identifier = self.record(bar(T="u", c=101.5), "2025-01-02T14:32:30Z")
        issues, valid = self.db.execute(
            "SELECT quality_issues,valid FROM observations WHERE id=?", (identifier,)
        ).fetchone()
        self.assertIn("receipt_clock_regression", json.loads(issues))
        self.assertEqual(valid, 0)
        with self.assertRaisesRegex(ValueError, "clock regression"):
            observations_as_of(self.db, "2025-01-02T14:33:00Z")

    def test_as_of_exposes_invalid_latest_revision_instead_of_falling_back(self):
        self.record(bar())
        with self.assertLogs("experiments.prospective_bars", level="WARNING"):
            invalid = self.record(bar(T="u", h=98), "2025-01-02T14:33:00Z")
        latest = observations_as_of(self.db, "2025-01-02T14:33:00Z")
        self.assertEqual(len(latest), 1)
        self.assertEqual((latest[0]["id"], latest[0]["valid"]), (invalid, 0))

    def test_unconfirmed_subscription_is_not_treated_as_valid(self):
        run = start_run(self.db, stamp("2025-01-02T14:30:00Z"))
        with self.assertLogs("experiments.prospective_bars", level="WARNING"):
            identifier = record_observation(self.db, bar(), stamp("2025-01-02T14:32:01Z"),
                                            run_id=run)
        valid, issues = self.db.execute("SELECT valid,quality_issues FROM observations WHERE id=?",
                                        (identifier,)).fetchone()
        self.assertEqual(valid, 0)
        self.assertIn("unconfirmed_subscription", json.loads(issues))
        self.assertEqual(coverage(self.db, run)["coverage"], "unmeasurable")

    def test_invalid_values_and_feed_are_preserved_and_flagged(self):
        with self.assertLogs("experiments.prospective_bars", level="WARNING"):
            identifier = self.record(bar(h=98.0, v=-1, feed="sip"))
        row = self.db.execute("SELECT valid,quality_issues,payload_json FROM observations WHERE id=?",
                              (identifier,)).fetchone()
        self.assertEqual(row[0], 0)
        self.assertEqual(set(json.loads(row[1])), {"invalid_ohlc", "invalid_volume", "feed_mismatch"})
        self.assertEqual(json.loads(row[2])["v"], -1)
        with self.assertLogs("experiments.prospective_bars", level="WARNING"):
            missing = self.record(bar(t=None, c=float("nan")))
        issues, payload = self.db.execute(
            "SELECT quality_issues,payload_json FROM observations WHERE id=?", (missing,)
        ).fetchone()
        self.assertIn("invalid_bar_timestamp", json.loads(issues))
        self.assertIn("invalid_c", json.loads(issues))
        self.assertEqual(json.loads(payload)["c"], "nan")

    def test_msgpack_timestamp_is_preserved(self):
        instant = int(stamp("2025-01-02T14:31:00Z").timestamp())
        identifier = self.record(bar(t=msgpack.Timestamp(instant, 0)))
        start, payload = self.db.execute(
            "SELECT bar_start_utc,payload_json FROM observations WHERE id=?", (identifier,)
        ).fetchone()
        self.assertEqual(start, "2025-01-02T14:31:00.000000+00:00")
        self.assertEqual(json.loads(payload)["t"], "2025-01-02T14:31:00+00:00")

    def test_missing_slots_only_inside_confirmed_collection_window(self):
        self.record(bar(), "2025-01-02T14:32:01Z")
        self.record(bar(timestamp="2025-01-02T14:33:00Z"), "2025-01-02T14:34:01Z")
        self.db.execute("UPDATE runs SET ended_utc=?,status='completed' WHERE id=?",
                        ("2025-01-02T14:35:10.000000+00:00", self.run_id))
        self.db.commit()
        report = coverage(self.db, self.run_id)
        msft = report["coverage"]["MSFT"]
        self.assertEqual(msft["expected_slots"], 4)
        self.assertEqual(msft["observed_slots"], 2)
        self.assertEqual(msft["unobserved_slots"], [
            "2025-01-02T14:32:00.000000+00:00",
            "2025-01-02T14:34:00.000000+00:00"])
        self.assertEqual(len(report["coverage"]["JPM"]["unobserved_slots"]), 4)

    def test_existing_unrelated_database_and_symlinks_are_rejected(self):
        path = Path(self.tmp.name) / "other.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE important (value TEXT)")
            db.execute("INSERT INTO important VALUES ('unchanged')")
            db.commit()
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "non-pilot"):
            open_store(path)
        self.assertEqual(path.read_bytes(), before)
        link = Path(self.tmp.name) / "link.sqlite"
        link.symlink_to(self.path)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            open_store(link)

    def test_stream_protocol_and_complete_run_without_network(self):
        class FakeSocket:
            def __init__(self):
                self.frames = [
                    [{"T": "success", "msg": "connected"}],
                    [{"T": "success", "msg": "authenticated"}],
                    [{"T": "subscription", "bars": list(SYMBOLS), "updatedBars": list(SYMBOLS)}],
                    [bar()],
                    [bar(T="u", c=101.5)],
                ]
                self.sent = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def recv(self):
                if self.frames:
                    return msgpack.packb(self.frames.pop(0))
                await asyncio.sleep(10)

            async def send(self, data):
                self.sent.append(msgpack.unpackb(data))

        socket = FakeSocket()
        run = asyncio.run(collect(self.db, "test-key", "test-secret", 1,
                                  connector=lambda *args, **kwargs: socket))
        self.assertEqual(socket.sent[1], {"action": "subscribe", "bars": list(SYMBOLS),
                                          "updatedBars": list(SYMBOLS)})
        self.assertEqual(self.db.execute("SELECT status FROM runs WHERE id=?", (run,)).fetchone()[0],
                         "completed")
        rows = self.db.execute("SELECT relation,origin,valid FROM observations WHERE run_id=? "
                               "ORDER BY id", (run,)).fetchall()
        self.assertEqual(rows, [("first", "prospective_stream", 1),
                                ("revision", "prospective_stream", 1)])

    def test_failed_authentication_is_not_reported_as_success(self):
        class BadSocket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def recv(self):
                if not hasattr(self, "started"):
                    self.started = True
                    return msgpack.packb([{"T": "success", "msg": "connected"}])
                return msgpack.packb([{"T": "error", "msg": "bad credentials"}])

            async def send(self, data):
                pass

        with self.assertRaisesRegex(RuntimeError, "authentication failed"):
            asyncio.run(collect(self.db, "test-key", "test-secret", 1,
                                connector=lambda *args, **kwargs: BadSocket()))
        failed = self.db.execute("SELECT status,subscribed_utc,error FROM runs "
                                 "WHERE status='failed'").fetchone()
        self.assertEqual(failed[0:2], ("failed", None))
        self.assertIn("authentication failed", failed[2])


if __name__ == "__main__":
    unittest.main()
