"""Build a reproducible, liquid NYSE/Nasdaq universe for paper experiments."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

import pandas as pd

from explore_stocks import DB_PATH

ALLOWED_EXCHANGES = {"NYSE", "NASDAQ"}
MIN_PRICE = 5.0
MIN_AVERAGE_DOLLAR_VOLUME = 10_000_000.0
LOOKBACK_SESSIONS = 20
MIN_SESSIONS = 15
EXCLUDED_NAME_TERMS = re.compile(
    r"\b(ETF|ETN|FUND|TRUST|WARRANT|RIGHTS?|PREFERRED|DEBENTURE|NOTES?|UNITS?)\b",
    re.IGNORECASE,
)


def _value(value: object) -> str:
    return str(getattr(value, "value", value)).upper()


def is_candidate_asset(asset: object) -> bool:
    return (
        bool(asset.tradable)
        and _value(asset.exchange) in ALLOWED_EXCHANGES
        and _value(asset.asset_class) == "US_EQUITY"
        and not EXCLUDED_NAME_TERMS.search(str(asset.name))
    )


def eligible_asset_symbols(assets: list, metrics: dict[str, tuple[float, float, int]]) -> list[str]:
    symbols = []
    for asset in assets:
        if not is_candidate_asset(asset):
            continue
        symbol = str(asset.symbol).upper()
        price, average_dollar_volume, sessions = metrics.get(symbol, (0.0, 0.0, 0))
        if (
            price >= MIN_PRICE
            and average_dollar_volume >= MIN_AVERAGE_DOLLAR_VOLUME
            and sessions >= MIN_SESSIONS
        ):
            symbols.append(symbol)
    return sorted(set(symbols))


def load_liquidity_metrics(
    db_path: Path,
    symbols: list[str],
    now: datetime | None = None,
) -> dict[str, tuple[float, float, int]]:
    if not db_path.is_file():
        raise FileNotFoundError(f"Cannot see training database: {db_path}")
    if not symbols:
        return {}

    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=60)).date().isoformat()
    uri = f"{db_path.resolve().as_uri()}?mode=ro&immutable=1"
    frames = []
    with sqlite3.connect(uri, uri=True) as connection:
        for offset in range(0, len(symbols), 500):
            chunk = symbols[offset:offset + 500]
            placeholders = ",".join("?" for _ in chunk)
            frames.append(pd.read_sql_query(
                f"SELECT symbol, ts_utc, close, volume FROM bars_5m "
                f"WHERE ts_utc >= ? AND symbol IN ({placeholders})",
                connection,
                params=[cutoff, *chunk],
            ))

    bars = pd.concat(frames, ignore_index=True)
    if bars.empty:
        return {}
    bars["timestamp"] = pd.to_datetime(bars["ts_utc"], utc=True, errors="coerce")
    bars["close"] = pd.to_numeric(bars["close"], errors="coerce")
    bars["volume"] = pd.to_numeric(bars["volume"], errors="coerce")
    bars = bars.dropna(subset=["timestamp", "close", "volume"])
    local_time = bars["timestamp"].dt.tz_convert("America/New_York")
    minutes = local_time.dt.hour * 60 + local_time.dt.minute
    bars = bars.loc[(minutes >= 570) & (minutes < 960)].copy()
    bars["session_date"] = local_time.loc[bars.index].dt.date

    today = now.astimezone(ZoneInfo("America/New_York")).date()
    if bars["session_date"].eq(today).any():
        bars = bars.loc[bars["session_date"] < today]
    session_dates = sorted(bars["session_date"].unique())[-LOOKBACK_SESSIONS:]
    bars = bars.loc[bars["session_date"].isin(session_dates)]
    if bars.empty:
        return {}

    daily = (
        bars.sort_values("timestamp")
        .assign(dollar_volume=bars["close"] * bars["volume"])
        .groupby(["symbol", "session_date"], sort=False)
        .agg(dollar_volume=("dollar_volume", "sum"), last_price=("close", "last"))
        .reset_index()
    )
    return {
        str(symbol): (float(group["last_price"].iloc[-1]),
                      float(group["dollar_volume"].mean()), len(group))
        for symbol, group in daily.groupby("symbol", sort=False)
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("paper_universe.json"))
    parser.add_argument("--db", type=Path, default=DB_PATH)
    args = parser.parse_args()

    key = os.environ.get("APCA_API_KEY_ID")
    secret = os.environ.get("APCA_API_SECRET_KEY")
    if not key or not secret:
        parser.error("Set APCA_API_KEY_ID and APCA_API_SECRET_KEY first.")

    try:
        from alpaca.trading.client import TradingClient
        from alpaca.trading.enums import AssetClass, AssetStatus
        from alpaca.trading.requests import GetAssetsRequest
    except ImportError as exc:
        raise RuntimeError("Install project requirements before selecting a universe.") from exc

    client = TradingClient(key, secret, paper=True)
    assets = client.get_all_assets(GetAssetsRequest(
        status=AssetStatus.ACTIVE,
        asset_class=AssetClass.US_EQUITY,
    ))
    candidates = [
        asset for asset in assets
        if asset.tradable and _value(asset.exchange) in ALLOWED_EXCHANGES
    ]
    symbols = sorted({str(asset.symbol).upper() for asset in candidates})
    metrics = load_liquidity_metrics(args.db, symbols)
    selected = eligible_asset_symbols(candidates, metrics)
    if not selected:
        raise RuntimeError("No symbols passed the historical data and liquidity filters.")

    document = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "filters": {
            "exchanges": sorted(ALLOWED_EXCHANGES),
            "minimum_price_usd": MIN_PRICE,
            "minimum_average_daily_dollar_volume_usd": MIN_AVERAGE_DOLLAR_VOLUME,
            "lookback_sessions": LOOKBACK_SESSIONS,
            "minimum_sessions_required": MIN_SESSIONS,
            "excluded_name_terms": EXCLUDED_NAME_TERMS.pattern,
            "note": "Name-based exclusions are heuristic; Alpaca does not expose a reliable ETF/common-stock classification field.",
        },
        "symbols": selected,
    }
    args.output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"Selected {len(selected)} symbols from {len(candidates)} tradable listings.")
    print(f"Wrote universe to {args.output}")


if __name__ == "__main__":
    main()