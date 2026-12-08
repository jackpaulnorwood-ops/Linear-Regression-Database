"""Append-only IEX minute-bar collection for research; never places orders."""

import argparse
import asyncio
import hashlib
import json
import logging
import math
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import exchange_calendars as xc
import msgpack
import pandas as pd
import websockets
from alpaca.common.enums import BaseURL


SYMBOLS = ("MSFT", "JPM", "SPY")
APP_ID = 0x52534231
SCHEMA_VERSION = 1
LOG = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE runs (
    id TEXT PRIMARY KEY, started_utc TEXT NOT NULL, subscribed_utc TEXT,
    ended_utc TEXT, status TEXT NOT NULL, feed TEXT NOT NULL, error TEXT
);
CREATE TABLE observations (
    id INTEGER PRIMARY KEY, run_id TEXT REFERENCES runs(id),
    symbol TEXT, bar_start_utc TEXT, bar_end_utc TEXT, received_utc TEXT NOT NULL,
    provider TEXT NOT NULL, feed TEXT NOT NULL, adjustment TEXT NOT NULL,
    collection_method TEXT NOT NULL, origin TEXT NOT NULL,
    message_type TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
    value_hash TEXT, previous_id INTEGER REFERENCES observations(id),
    duplicate_of INTEGER REFERENCES observations(id), relation TEXT NOT NULL,
    valid INTEGER NOT NULL, quality_issues TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE INDEX observations_lookup ON observations
    (symbol, bar_start_utc, provider, feed, adjustment, origin, id);
CREATE INDEX observations_run_time ON observations (run_id, received_utc);
CREATE TRIGGER observations_no_update BEFORE UPDATE ON observations
BEGIN SELECT RAISE(ABORT, 'observations are append-only'); END;
CREATE TRIGGER observations_no_delete BEFORE DELETE ON observations
BEGIN SELECT RAISE(ABORT, 'observations are append-only'); END;
"""


def utc_text(value):
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        raise ValueError("A timezone-aware timestamp is required")
    return timestamp.tz_convert("UTC").isoformat(timespec="microseconds")


def now_utc():
    return datetime.now(timezone.utc)


def open_store(path):
    """Create a new pilot store or open one bearing this application's marker."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError("Research database path must not be a symbolic link")
    if not path.exists():
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        db = sqlite3.connect(path)
        try:
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.executescript(SCHEMA)
            db.execute("INSERT INTO metadata VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
            db.commit()
        except BaseException:
            db.close()
            raise
    else:
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as check:
            app_id = check.execute("PRAGMA application_id").fetchone()[0]
            if app_id != APP_ID:
                raise ValueError("Refusing to write to a non-pilot database")
            version = check.execute(
                "SELECT value FROM metadata WHERE key='schema_version'"
            ).fetchone()
            if version != (str(SCHEMA_VERSION),):
                raise ValueError("Unsupported research database schema")
        db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def json_safe(value):
    if isinstance(value, msgpack.Timestamp):
        return pd.Timestamp(value.to_unix_nano(), unit="ns", tz="UTC").isoformat()
    if isinstance(value, datetime):
        return utc_text(value)
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


def _bar_time(value):
    if isinstance(value, msgpack.Timestamp):
        value = pd.Timestamp(value.to_unix_nano(), unit="ns", tz="UTC")
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp) or timestamp.tzinfo is None:
        raise ValueError("bar timestamp is missing or has no timezone")
    timestamp = timestamp.tz_convert("UTC")
    if timestamp.second or timestamp.microsecond or timestamp.nanosecond:
        raise ValueError("bar timestamp is not aligned to a minute")
    return timestamp


def record_observation(db, payload, received_at, *, run_id=None, feed="iex",
                       adjustment="not_provided", origin="prospective_stream",
                       collection_method="alpaca_websocket"):
    """Record all arrivals, including malformed messages and duplicates."""
    if origin not in ("prospective_stream", "historical_backfill"):
        raise ValueError("Unknown observation origin")
    if not feed or not adjustment or not collection_method:
        raise ValueError("Feed, adjustment, and collection method are required")
    if origin == "historical_backfill" and collection_method == "alpaca_websocket":
        raise ValueError("Historical backfills must identify their actual collection method")
    received = utc_text(received_at)
    raw = json_safe(payload)
    payload_json = json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False)
    issues = []
    if origin == "prospective_stream":
        run = db.execute("SELECT subscribed_utc,status,feed FROM runs WHERE id=?",
                         (run_id,)).fetchone()
        if not run or not run[0] or run[1] != "subscribed" or received < run[0]:
            issues.append("unconfirmed_subscription")
        elif feed != run[2]:
            issues.append("feed_mismatch_run")
    symbol = payload.get("S")
    if symbol not in SYMBOLS:
        issues.append("unexpected_symbol")
    try:
        start = _bar_time(payload.get("t"))
        start_text, end_text = utc_text(start), utc_text(start + pd.Timedelta(minutes=1))
        if origin == "prospective_stream" and pd.Timestamp(received) < start + pd.Timedelta(minutes=1):
            issues.append("bar_not_closed_at_receipt")
    except (TypeError, ValueError, OverflowError):
        start_text = end_text = None
        issues.append("invalid_bar_timestamp")
    if payload.get("T") not in ("b", "u"):
        issues.append("unexpected_message_type")
    if payload.get("feed") not in (None, feed):
        issues.append("feed_mismatch")
    values = []
    for key in ("o", "h", "l", "c", "v"):
        value = payload.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            issues.append(f"invalid_{key}")
            values.append(None)
        else:
            values.append(float(value))
    o, h, low, c, volume = values
    if all(value is not None for value in (o, h, low, c)):
        if min(o, h, low, c) <= 0 or h < max(o, low, c) or low > min(o, h, c):
            issues.append("invalid_ohlc")
    if volume is not None and volume <= 0:
        issues.append("invalid_volume")
    content = {key: raw.get(key) for key in ("o", "h", "l", "c", "v", "vw", "n")}
    value_hash = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"),
                                           allow_nan=False).encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = duplicate = None
        relation = "first"
        if run_id is not None:
            latest = db.execute("SELECT MAX(received_utc) FROM observations WHERE run_id=?",
                                (run_id,)).fetchone()[0]
            if latest is not None and received < latest:
                issues.append("receipt_clock_regression")
        if isinstance(symbol, str) and start_text is not None:
            key = (symbol, start_text, "alpaca", feed, adjustment, origin, collection_method)
            previous = db.execute(
                "SELECT id, value_hash FROM observations WHERE symbol=? AND bar_start_utc=? "
                "AND provider=? AND feed=? AND adjustment=? AND origin=? AND collection_method=? "
                "ORDER BY id DESC LIMIT 1", key).fetchone()
            duplicate = db.execute(
                "SELECT id FROM observations WHERE symbol=? AND bar_start_utc=? AND provider=? "
                "AND feed=? AND adjustment=? AND origin=? AND collection_method=? AND value_hash=? "
                "ORDER BY id LIMIT 1", (*key, value_hash)).fetchone()
            if previous:
                relation = "duplicate" if previous[1] == value_hash else "revision"
            other_feed = db.execute(
                "SELECT 1 FROM observations WHERE symbol=? AND bar_start_utc=? AND provider=? "
                "AND feed<>? LIMIT 1", (symbol, start_text, "alpaca", feed),
            ).fetchone()
            if other_feed:
                issues.append("multiple_feeds_for_interval")
        cursor = db.execute(
            "INSERT INTO observations (run_id,symbol,bar_start_utc,bar_end_utc,received_utc,"
            "provider,feed,adjustment,collection_method,origin,message_type,open,high,low,close,"
            "volume,value_hash,previous_id,duplicate_of,relation,valid,quality_issues,payload_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, symbol if isinstance(symbol, str) else None, start_text, end_text,
             received, "alpaca", feed, adjustment, collection_method, origin, payload.get("T"),
             *values, value_hash, previous[0] if previous else None,
             duplicate[0] if duplicate else None, relation,
             int(not any(issue != "multiple_feeds_for_interval" for issue in issues)),
             json.dumps(issues), payload_json),
        )
    if issues:
        LOG.warning("Observation %s has quality issues: %s", cursor.lastrowid, ", ".join(issues))
    return cursor.lastrowid


def start_run(db, started_at):
    run_id = str(uuid.uuid4())
    db.execute("INSERT INTO runs (id,started_utc,status,feed) VALUES (?,?,?,?)",
               (run_id, utc_text(started_at), "connecting", "iex"))
    db.commit()
    return run_id


def coverage(db, run_id):
    row = db.execute(
        "SELECT subscribed_utc,ended_utc,status FROM runs WHERE id=?", (run_id,)
    ).fetchone()
    if row is None:
        raise ValueError("Unknown collection run")
    subscribed, ended, status = row
    if not subscribed or not ended:
        return {"run_id": run_id, "status": status, "coverage": "unmeasurable"}
    start, end = pd.Timestamp(subscribed), pd.Timestamp(ended)
    calendar = xc.get_calendar("XNYS", start=(start - pd.Timedelta(days=1)).date(),
                               end=(end + pd.Timedelta(days=1)).date())
    slots = []
    for session in calendar.sessions:
        opening, closing_time = calendar.session_open(session), calendar.session_close(session)
        slots.extend(pd.date_range(opening, closing_time, freq="1min", inclusive="left"))
    expected = [utc_text(slot) for slot in slots
                if slot >= start and slot + pd.Timedelta(minutes=1) <= end]
    result = {}
    for symbol in SYMBOLS:
        received = {r[0] for r in db.execute(
            "SELECT DISTINCT bar_start_utc FROM observations WHERE run_id=? AND symbol=? "
            "AND origin='prospective_stream' AND valid=1", (run_id, symbol),
        )}
        missing = [slot for slot in expected if slot not in received]
        result[symbol] = {"expected_slots": len(expected), "observed_slots": len(expected)-len(missing),
                          "unobserved_slots": missing}
    return {"run_id": run_id, "status": status, "coverage": result,
            "note": "Unobserved slots may be no eligible IEX trades, halts, or collection gaps."}


def observations_as_of(db, timestamp):
    """Return each recorded IEX interval's latest arrival known by the cutoff."""
    cutoff = utc_text(timestamp)
    if db.execute(
        "SELECT 1 FROM observations WHERE origin='prospective_stream' "
        "AND quality_issues LIKE '%receipt_clock_regression%' LIMIT 1"
    ).fetchone():
        raise ValueError("Receipt clock regression detected; as-of ordering is not trustworthy")
    old_factory = db.row_factory
    db.row_factory = sqlite3.Row
    try:
        rows = db.execute(
            "WITH ranked AS (SELECT *,ROW_NUMBER() OVER (PARTITION BY symbol,bar_start_utc,"
            "provider,feed,adjustment ORDER BY received_utc DESC,id DESC) AS position "
            "FROM observations WHERE origin='prospective_stream' AND feed='iex' "
            "AND symbol IS NOT NULL AND bar_start_utc IS NOT NULL AND received_utc<=?) "
            "SELECT id,run_id,symbol,bar_start_utc,bar_end_utc,received_utc,provider,feed,"
            "adjustment,collection_method,message_type,open,high,low,close,volume,relation,"
            "valid,quality_issues,payload_json FROM ranked WHERE position=1 "
            "ORDER BY symbol,bar_start_utc", (cutoff,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        db.row_factory = old_factory


async def collect(db, api_key, secret_key, duration_seconds, *, connector=websockets.connect):
    if not api_key or not secret_key:
        raise ValueError("Set ALPACA_API_KEY and ALPACA_SECRET_KEY in the environment")
    if not 1 <= duration_seconds <= 3600:
        raise ValueError("Collection duration must be between 1 and 3600 seconds")
    run_id = start_run(db, now_utc())
    endpoint = f"{BaseURL.MARKET_DATA_STREAM.value}/v2/iex"
    subscribed = False
    status, error = "failed", None
    loop = asyncio.get_running_loop()
    deadline = loop.time() + duration_seconds
    capture_ended = None

    async def receive(ws):
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise asyncio.TimeoutError
        frame = await asyncio.wait_for(ws.recv(), timeout=remaining)
        return msgpack.unpackb(frame), now_utc()

    try:
        async with asyncio.timeout(duration_seconds):
            async with connector(endpoint, additional_headers={"Content-Type": "application/msgpack"}) as ws:
                try:
                    messages, _ = await receive(ws)
                    if not any(m.get("T") == "success" and m.get("msg") == "connected" for m in messages):
                        raise RuntimeError("Alpaca did not confirm the connection")
                    await ws.send(msgpack.packb({"action": "auth", "key": api_key, "secret": secret_key}))
                    messages, _ = await receive(ws)
                    if not any(m.get("T") == "success" and m.get("msg") == "authenticated" for m in messages):
                        raise RuntimeError("Alpaca authentication failed")
                    await ws.send(msgpack.packb({"action": "subscribe", "bars": SYMBOLS,
                                                 "updatedBars": SYMBOLS}))
                    while True:
                        messages, received_at = await receive(ws)
                        for message in messages:
                            kind = message.get("T")
                            if kind == "error":
                                raise RuntimeError(f"Alpaca stream error code {message.get('code')}")
                            if kind == "subscription":
                                if not all(set(SYMBOLS) <= set(message.get(k, []))
                                           for k in ("bars", "updatedBars")):
                                    raise RuntimeError("Alpaca did not confirm all requested subscriptions")
                                if not subscribed:
                                    subscribed = True
                                    db.execute("UPDATE runs SET subscribed_utc=?,status=? WHERE id=?",
                                               (utc_text(received_at), "subscribed", run_id))
                                    db.commit()
                            elif kind in ("b", "u"):
                                record_observation(db, message, received_at, run_id=run_id)
                finally:
                    capture_ended = now_utc()
    except TimeoutError:
        if subscribed and loop.time() >= deadline:
            status = "completed"
        else:
            error = "Stream timed out before the requested collection period ended"
    except asyncio.CancelledError:
        error = "Collection cancelled"
        raise
    except (OSError, RuntimeError, websockets.WebSocketException, ValueError, TypeError,
            sqlite3.Error, msgpack.exceptions.UnpackException) as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        db.execute("UPDATE runs SET ended_utc=?,status=?,error=? WHERE id=?",
                   (utc_text(capture_ended or now_utc()), status, error, run_id))
        db.commit()
    if status != "completed":
        raise RuntimeError(f"Collection failed (run {run_id}): {error}")
    return run_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="Separate research SQLite database")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    capture = commands.add_parser("collect")
    capture.add_argument("--seconds", type=int, default=120)
    report = commands.add_parser("report")
    report.add_argument("--run-id", help="Report one run; default lists run summaries")
    snapshot = commands.add_parser("as-of")
    snapshot.add_argument("--at", required=True, help="Timezone-aware inclusive receipt cutoff")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if args.command != "init" and not args.db.exists():
        parser.error("Research database does not exist; run init first")
    if args.command == "collect":
        key, secret = os.getenv("ALPACA_API_KEY"), os.getenv("ALPACA_SECRET_KEY")
        if not key or not secret:
            parser.error("Set ALPACA_API_KEY and ALPACA_SECRET_KEY in the environment")
    with closing(open_store(args.db)) as db:
        if args.command == "collect":
            run = asyncio.run(collect(db, key, secret, args.seconds))
            print(json.dumps(coverage(db, run), indent=2))
        elif args.command == "report" and args.run_id:
            print(json.dumps(coverage(db, args.run_id), indent=2))
        elif args.command == "report":
            counts = {"prospective_stream": 0, "historical_backfill": 0}
            counts.update(db.execute("SELECT origin,COUNT(*) FROM observations GROUP BY origin"))
            relations = dict(db.execute("SELECT relation,COUNT(*) FROM observations GROUP BY relation"))
            invalid = db.execute("SELECT COUNT(*) FROM observations WHERE valid=0").fetchone()[0]
            mixed = db.execute("SELECT COUNT(*) FROM (SELECT symbol,bar_start_utc FROM observations "
                               "WHERE symbol IS NOT NULL AND bar_start_utc IS NOT NULL "
                               "GROUP BY symbol,bar_start_utc HAVING COUNT(DISTINCT feed)>1)").fetchone()[0]
            intervals = db.execute(
                "SELECT COUNT(*) FROM (SELECT symbol,bar_start_utc,feed FROM observations "
                "WHERE origin='prospective_stream' AND valid=1 GROUP BY symbol,bar_start_utc,feed)"
            ).fetchone()[0]
            runs = [dict(zip(("id", "started_utc", "subscribed_utc", "ended_utc", "status", "error"), row))
                    for row in db.execute("SELECT id,started_utc,subscribed_utc,ended_utc,status,error "
                                          "FROM runs ORDER BY started_utc")]
            print(json.dumps({"observation_counts": counts, "relations": relations,
                              "valid_prospective_intervals": intervals, "invalid_observations": invalid,
                              "mixed_feed_intervals": mixed,
                              "runs": runs}, indent=2))
        elif args.command == "as-of":
            print(json.dumps(observations_as_of(db, args.at), indent=2))
        else:
            print(f"Research database ready: {args.db}")


if __name__ == "__main__":
    main()
