"""Build an isolated, chronological research dataset from local SQLite bars."""

import argparse
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd


BAR_COLUMNS = ("symbol", "ts_utc", "open", "high", "low", "close", "volume",
               "source", "source_pri", "n_1m", "feed", "adjustment")
HORIZONS = (15, 30, 60, 120)


def _utc_timestamp(value):
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        raise ValueError(f"Timestamp must include a timezone: {value}")
    return timestamp.tz_convert("UTC")


def read_snapshot(database, symbols, start, end):
    """Read one consistent SQLite snapshot, including the live WAL."""
    frames = []
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        for symbol in symbols:
            invalid = db.execute(
                "SELECT ts_utc FROM bars_5m WHERE symbol = ? AND "
                "(typeof(ts_utc) != 'text' OR "
                "strftime('%Y-%m-%dT%H:%M:%S+00:00', ts_utc, '+0 seconds') IS NOT ts_utc) "
                "LIMIT 1", (symbol,),
            ).fetchone()
            if invalid is not None:
                raise ValueError(f"Noncanonical source timestamp for {symbol}: {invalid[0]!r}")
            frame = pd.read_sql_query(
                f"SELECT {', '.join(BAR_COLUMNS)} FROM bars_5m "
                "WHERE symbol = ? AND ts_utc >= ? AND ts_utc < ? ORDER BY ts_utc",
                db, params=(symbol, f"{start}T00:00:00+00:00",
                            f"{end}T00:00:00+00:00"),
            )
            frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def session_grid(symbols, start, end):
    calendar = xc.get_calendar("XNYS", start=start, end=end)
    frames = []
    for session in calendar.sessions:
        if session.date() >= date.fromisoformat(end):
            continue
        opening = calendar.session_open(session)
        closing = calendar.session_close(session)
        times = pd.date_range(opening, closing, freq="5min", inclusive="left")
        for symbol in symbols:
            frames.append(pd.DataFrame({
                "symbol": symbol, "bar_start": times,
                "session_date": str(session.date()), "session_close": closing,
            }))
    if not frames:
        raise ValueError("No exchange sessions in the requested date range")
    return pd.concat(frames, ignore_index=True)


def build_dataset(raw, symbols, start, end, publication_lag_seconds=0):
    if publication_lag_seconds < 0 or publication_lag_seconds >= min(HORIZONS) * 60:
        raise ValueError("Publication lag must be nonnegative and less than 15 minutes")
    bars = raw.copy()
    parsed = pd.to_datetime(bars["ts_utc"], utc=True, errors="coerce")
    canonical = parsed.dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    if len(bars) and (parsed.isna().any() or not canonical.equals(bars["ts_utc"])):
        raise ValueError("Source contains invalid or noncanonical UTC timestamps")
    bars["bar_start"] = parsed
    if bars.duplicated(["symbol", "bar_start"]).any():
        raise ValueError("Duplicate normalized symbol/timestamp keys in source snapshot")

    grid = session_grid(symbols, start, end)
    data = grid.merge(bars.drop(columns="ts_utc"), how="left",
                      on=["symbol", "bar_start"], validate="one_to_one",
                      indicator=True)
    data["bar_observed"] = data.pop("_merge").eq("both")
    for column in ("open", "high", "low", "close", "volume"):
        data[column] = pd.to_numeric(data[column], errors="coerce")
    finite = np.isfinite(data[["open", "high", "low", "close", "volume"]]).all(axis=1)
    data["bar_valid"] = (
        data["bar_observed"] & finite & (data["volume"] > 0)
        & (data[["open", "high", "low", "close"]] > 0).all(axis=1)
        & (data["high"] >= data[["open", "low", "close"]].max(axis=1))
        & (data["low"] <= data[["open", "high", "close"]].min(axis=1))
    )
    data["observation_status"] = np.select(
        [~data["bar_observed"], ~data["bar_valid"]],
        ["missing_unknown_cause", "invalid_observed"], default="observed")
    data = data.sort_values(["symbol", "bar_start"]).reset_index(drop=True)
    data["decision_time"] = (data["bar_start"] + pd.Timedelta(minutes=5)
                             + pd.Timedelta(seconds=publication_lag_seconds))
    valid_close = data["close"].where(data["bar_valid"])
    previous_close = valid_close.groupby([data["symbol"], data["session_date"]]).shift()
    data["return_1_pct"] = (valid_close / previous_close - 1) * 100
    data["feature_ready"] = data["return_1_pct"].notna()

    for horizon in HORIZONS:
        targets = data[["symbol", "bar_start", "bar_observed", "bar_valid", "close"]].copy()
        targets["bar_start"] -= pd.Timedelta(minutes=horizon)
        targets = targets.rename(columns={"bar_observed": "target_observed",
                                          "bar_valid": "target_valid",
                                          "close": "target_close"})
        aligned = data[["symbol", "bar_start"]].merge(
            targets, on=["symbol", "bar_start"], how="left", validate="one_to_one")
        target_start = data["bar_start"] + pd.Timedelta(minutes=horizon)
        target_time = target_start + pd.Timedelta(minutes=5, seconds=publication_lag_seconds)
        within_session = target_start < data["session_close"]
        target_observed = aligned["target_observed"].fillna(False).astype(bool)
        target_valid = aligned["target_valid"].fillna(False).astype(bool)
        status = np.select(
            [~data["bar_observed"], data["bar_observed"] & ~data["bar_valid"],
             ~within_session, ~target_observed, ~target_valid],
            ["missing_decision_bar", "invalid_decision_bar", "outside_session",
             "missing_target_bar", "invalid_target_bar"], default="observed")
        data[f"label_status_{horizon}m"] = status
        data[f"label_time_{horizon}m"] = target_time.where(status == "observed")
        data[f"return_{horizon}m_pct"] = (
            (aligned["target_close"] / data["close"] - 1) * 100
        ).where(status == "observed")
    return data


def add_fold(data, validation_start, validation_end):
    start, end = _utc_timestamp(validation_start), _utc_timestamp(validation_end)
    if start >= end:
        raise ValueError("Validation start must precede validation end")
    result = data.copy()
    decision = result["decision_time"]
    result["fold_period"] = np.select(
        [decision < start, (decision >= start) & (decision < end)],
        ["train", "validation"], default="outside")
    for horizon in HORIZONS:
        label = result[f"label_time_{horizon}m"]
        result[f"train_eligible_{horizon}m"] = (
            (decision < start) & result["feature_ready"] & label.notna() & (label < start))
        result[f"validation_evaluable_{horizon}m"] = (
            (decision >= start) & (decision < end) & result["feature_ready"]
            & label.notna() & (label < end))
    return result


def write_snapshot(database, output, symbols, start, end, publication_lag_seconds=0,
                   validation_start=None, validation_end=None):
    start_day, end_day = date.fromisoformat(start), date.fromisoformat(end)
    if start_day.isoformat() != start or end_day.isoformat() != end:
        raise ValueError("Dates must use YYYY-MM-DD format")
    if start_day >= end_day:
        raise ValueError("Start must precede the exclusive end date")
    if not symbols or len(set(symbols)) != len(symbols):
        raise ValueError("Provide unique, nonempty symbols")
    if any(not symbol or symbol != symbol.strip().upper() for symbol in symbols):
        raise ValueError("Symbols must be nonempty uppercase identifiers")
    if (validation_start is None) != (validation_end is None):
        raise ValueError("Both validation boundaries must be provided together")
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    raw = read_snapshot(database, symbols, start, end)
    dataset = build_dataset(raw, symbols, start, end, publication_lag_seconds)
    if validation_start is not None:
        dataset = add_fold(dataset, validation_start, validation_end)

    output.mkdir(parents=False, exist_ok=False)
    raw_path, dataset_path = output / "raw_bars.csv", output / "dataset.csv"
    raw.to_csv(raw_path, index=False)
    dataset.to_csv(dataset_path, index=False)
    counts = {}
    for symbol, group in dataset.groupby("symbol", sort=True):
        counts[symbol] = {
            "scheduled_slots": len(group),
            "observed_slots": int(group["bar_observed"].sum()),
            "raw_rows": int(raw["symbol"].eq(symbol).sum()),
            "raw_rows_outside_regular_grid": (
                int(raw["symbol"].eq(symbol).sum()) - int(group["bar_observed"].sum())),
            "invalid_observed_slots": int((group["bar_observed"] & ~group["bar_valid"]).sum()),
            "feature_ready_slots": int(group["feature_ready"].sum()),
            "labels": {str(h): group[f"label_status_{h}m"].value_counts().to_dict()
                       for h in HORIZONS},
        }
    checksums = {}
    for path in (raw_path, dataset_path):
        digest = hashlib.sha256()
        with path.open("rb") as file:
            for block in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(block)
        checksums[path.name] = digest.hexdigest()
    manifest = {
        "schema_version": 1, "source_database": str(database.resolve()),
        "export_completed_utc": datetime.now(timezone.utc).isoformat(),
        "snapshot_method": "single read-only SQLite transaction including WAL",
        "symbols": symbols, "start_session": start, "end_session_exclusive": end,
        "calendar": "XNYS", "exchange_calendars_version": xc.__version__,
        "pandas_version": pd.__version__, "numpy_version": np.__version__,
        "python_version": sys.version, "builder_sha256": hashlib.sha256(
            Path(__file__).read_bytes()).hexdigest(),
        "publication_lag_seconds": publication_lag_seconds,
        "validation_start": validation_start, "validation_end_exclusive": validation_end,
        "bar_time_convention": "five-minute interval start",
        "decision_assumption": "bar available at interval end plus configured lag",
        "label_assumption": "same-session close-to-close statistical return, not an executable fill",
        "point_in_time_limitation": (
            "Source collection and revision availability times and corporate-action knowledge "
            "times are unknown; this snapshot is not certified point-in-time."
        ),
        "raw_rows": len(raw), "counts": counts,
        "sha256": checksums,
    }
    temporary_manifest = output / ".manifest.json.tmp"
    with temporary_manifest.open("x", encoding="utf-8") as file:
        json.dump(manifest, file, indent=2, allow_nan=False)
        file.write("\n")
    temporary_manifest.replace(output / "manifest.json")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True,
                        help="New directory; existing directories are never overwritten")
    parser.add_argument("--symbols", nargs="+", required=True)
    parser.add_argument("--start", required=True, help="First session date, YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="Exclusive session date, YYYY-MM-DD")
    parser.add_argument("--publication-lag-seconds", type=int, default=0)
    parser.add_argument("--validation-start", help="Timezone-aware validation start")
    parser.add_argument("--validation-end", help="Timezone-aware exclusive validation end")
    args = parser.parse_args()
    manifest = write_snapshot(args.db, args.output, args.symbols, args.start, args.end,
                              args.publication_lag_seconds, args.validation_start,
                              args.validation_end)
    print(json.dumps({"output": str(args.output), "raw_rows": manifest["raw_rows"],
                      "counts": manifest["counts"]}, indent=2))


if __name__ == "__main__":
    main()
