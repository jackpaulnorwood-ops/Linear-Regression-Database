"""Make one Q-learning decision using Alpaca's paper-trading account."""

import argparse
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from paper_universe import is_candidate_asset
from q_learning import QLearningAgent, prepare_bars, state_key


def validate_submission_readiness(
    model: dict, enabled: str | None, allow_unvalidated: bool = False
) -> None:
    if model.get("paper_ready") is not True and not allow_unvalidated:
        reason = model.get("paper_ready_reason") or "model has not been approved"
        raise RuntimeError(
            f"Model is not approved for paper trading: {reason}. "
            "Use --allow-unvalidated-paper-model only for an explicitly approved experiment."
        )
    if (enabled or "").strip().lower() != "true":
        raise RuntimeError(
            "Paper order submission is disabled. Set PAPER_TRADING_ENABLED=true "
            "after reviewing the model and account."
        )


def select_target_symbols(signal_edges: dict[str, float], max_positions: int) -> list[str]:
    ranked = sorted(
        ((symbol, edge) for symbol, edge in signal_edges.items() if edge > 0),
        key=lambda item: (-item[1], item[0]),
    )
    return [symbol for symbol, _ in ranked[:max_positions]]


def calculate_entry_notional(
    available_exposure: float,
    candidate_count: int,
    available_slots: int,
    per_order_cap: float,
) -> float:
    entries = min(candidate_count, available_slots)
    if entries <= 0 or available_exposure <= 0:
        return 0.0
    return min(per_order_cap, available_exposure / entries)


def fetch_recent_bars(symbol: str, key: str, secret: str) -> pd.DataFrame:
    try:
        from alpaca.data.enums import DataFeed
        from alpaca.data.historical import StockHistoricalDataClient
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
    except ImportError as exc:
        raise RuntimeError(
            "Alpaca support is not installed. Install the project requirements first."
        ) from exc

    client = StockHistoricalDataClient(key, secret)
    now = datetime.now(timezone.utc)
    request = StockBarsRequest(
        symbol_or_symbols=symbol,
        timeframe=TimeFrame(5, TimeFrameUnit.Minute),
        feed=DataFeed.IEX,
        start=now - timedelta(days=7),
        end=now,
        limit=1000,
    )
    response = client.get_stock_bars(request).df
    if response.empty:
        raise RuntimeError(f"Alpaca returned no recent bars for {symbol}.")
    if isinstance(response.index, pd.MultiIndex):
        response = response.xs(symbol, level="symbol")
    data = response.reset_index()
    if "timestamp" not in data and "index" in data:
        data = data.rename(columns={"index": "timestamp"})
    data["ts_utc"] = data["timestamp"]

    # Exclude the current, potentially incomplete five-minute bar.
    completed_before = pd.Timestamp.now(tz="UTC").floor("5min")
    data = data.loc[pd.to_datetime(data["ts_utc"], utc=True) < completed_before]
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=Path("q_learning_model.json"))
    parser.add_argument("--notional", type=float, default=100.0,
                        help="Maximum dollar amount for one new position (default: 100)")
    parser.add_argument(
        "--max-exposure",
        type=float,
        default=100.0,
        help="Maximum total market value across the account (default: 100)",
    )
    parser.add_argument(
        "--max-positions",
        type=int,
        default=10,
        help="Maximum number of simultaneous account positions (default: 10)",
    )
    parser.add_argument(
        "--manage-existing-position",
        action="store_true",
        help="Allow the model to close existing long positions in its symbol universe",
    )
    parser.add_argument(
        "--submit-paper-order",
        action="store_true",
        help="Submit the required market order to Alpaca paper trading; otherwise dry-run",
    )
    parser.add_argument(
        "--allow-unvalidated-paper-model",
        action="store_true",
        help="Allow experimental paper orders from a model not marked paper-ready",
    )
    parser.add_argument(
        "--require-market-open",
        action="store_true",
        help="Skip the decision unless Alpaca reports the regular market is open",
    )
    args = parser.parse_args()
    if args.notional <= 0:
        parser.error("--notional must be positive")
    if args.max_exposure <= 0:
        parser.error("--max-exposure must be positive")
    if args.max_positions < 1:
        parser.error("--max-positions must be at least 1")
    if args.allow_unvalidated_paper_model and not args.submit_paper_order:
        parser.error("--allow-unvalidated-paper-model requires --submit-paper-order")

    agent, model = QLearningAgent.load(args.model)
    if args.submit_paper_order:
        validate_submission_readiness(
            model,
            os.environ.get("PAPER_TRADING_ENABLED"),
            allow_unvalidated=args.allow_unvalidated_paper_model,
        )
    symbols = sorted(set(model["symbol"].upper().split("+")))
    if not symbols or any(not symbol for symbol in symbols):
        raise RuntimeError("The model does not contain a valid symbol universe.")

    key = os.environ.get("APCA_API_KEY_ID")
    secret = os.environ.get("APCA_API_SECRET_KEY")
    if not key or not secret:
        raise RuntimeError(
            "Set APCA_API_KEY_ID and APCA_API_SECRET_KEY in your environment."
        )

    try:
        from alpaca.trading.client import TradingClient
        from alpaca.trading.enums import AssetClass, AssetStatus
        from alpaca.trading.enums import OrderSide, OrderType, QueryOrderStatus, TimeInForce
        from alpaca.trading.requests import GetAssetsRequest, GetOrdersRequest, MarketOrderRequest
    except ImportError as exc:
        raise RuntimeError(
            "Alpaca support is not installed. Install the project requirements first."
        ) from exc

    # paper=True is deliberate; this script has no live-trading mode.
    client = TradingClient(key, secret, paper=True)
    if args.require_market_open or args.submit_paper_order:
        if not client.get_clock().is_open:
            print("Alpaca reports the market is closed; no decision or order was made.")
            return

    assets = client.get_all_assets(GetAssetsRequest(
        status=AssetStatus.ACTIVE,
        asset_class=AssetClass.US_EQUITY,
    ))
    eligible_symbols = {
        str(asset.symbol).upper()
        for asset in assets
        if is_candidate_asset(asset)
    }
    live_symbols = [symbol for symbol in symbols if symbol in eligible_symbols]
    unavailable_symbols = sorted(set(symbols) - set(live_symbols))
    if unavailable_symbols:
        print(f"Skipping inactive or filtered model symbols: {', '.join(unavailable_symbols)}")
    if not live_symbols:
        print("No model symbols are currently active and eligible; no decision was made.")
        return

    positions = {position.symbol: position for position in client.get_all_positions()}
    for symbol, position in positions.items():
        if float(position.qty) < 0:
            raise RuntimeError(f"Unexpected short position in {symbol}; refusing to trade.")

    open_orders = client.get_orders(
        filter=GetOrdersRequest(status=QueryOrderStatus.OPEN)
    )
    if open_orders:
        raise RuntimeError("Open account orders exist; refusing to rebalance the portfolio.")

    samples_by_symbol = {}
    signal_edges = {}
    for symbol in live_symbols:
        try:
            samples = prepare_bars(fetch_recent_bars(symbol, key, secret), require_next=False)
        except (RuntimeError, ValueError) as exc:
            print(f"Skipping {symbol}: {exc}")
            continue
        latest = samples.iloc[-1]
        if pd.Timestamp.now(tz="UTC") - latest["timestamp"] > pd.Timedelta(minutes=15):
            print(f"Skipping {symbol}: most recent completed bar is stale.")
            continue
        samples_by_symbol[symbol] = latest
        position = positions.get(symbol)
        current_state = int(float(position.qty) > 0) if position else 0
        values = agent.values(state_key(latest, current_state, agent.bins))
        if values[1] > values[0]:
            signal_edges[symbol] = values[1] - values[0]

    unmanaged_count = sum(symbol not in samples_by_symbol for symbol in positions)
    target_limit = max(0, args.max_positions - unmanaged_count)
    target_symbols = set(select_target_symbols(signal_edges, target_limit))
    current_exposure = 0.0
    for symbol, position in positions.items():
        try:
            current_exposure += abs(float(position.market_value))
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"Cannot determine current market value for {symbol}.") from exc

    sell_symbols = sorted(
        symbol for symbol in samples_by_symbol
        if symbol in positions and symbol not in target_symbols
    )
    if sell_symbols and not args.manage_existing_position and args.submit_paper_order:
        raise RuntimeError(
            "The model wants to close positions in " + ", ".join(sell_symbols)
            + "; confirm this is a dedicated bot account and enable position management."
        )

    print("Account mode: Alpaca paper trading")
    print(f"Model symbols: {len(symbols)}; eligible live symbols: {len(live_symbols)}")
    print(f"Fresh decisions: {len(samples_by_symbol)}; target long positions: {len(target_symbols)}")
    print(f"Current account exposure: ${current_exposure:.2f} / ${args.max_exposure:.2f}")
    if target_symbols:
        print("Target longs: " + ", ".join(sorted(target_symbols)))
    if sell_symbols:
        print("Target exits: " + ", ".join(sell_symbols))

    new_targets = [
        symbol for symbol in sorted(target_symbols, key=lambda item: (-signal_edges[item], item))
        if symbol not in positions
    ]
    available_exposure = max(0.0, args.max_exposure - current_exposure)
    available_slots = max(0, args.max_positions - len(positions))
    entry_notional = calculate_entry_notional(
        available_exposure, len(new_targets), available_slots, args.notional
    )
    if not args.submit_paper_order:
        print("Dry run only. Re-run with --submit-paper-order to submit paper orders.")
        if new_targets and entry_notional >= 1.0:
            print(f"Proposed entry size: ${entry_notional:.2f} per new position")
        return

    submitted_orders = []
    for symbol in sell_symbols:
        order = MarketOrderRequest(
            symbol=symbol,
            qty=float(positions[symbol].qty),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            time_in_force=TimeInForce.DAY,
        )
        submitted_orders.append(client.submit_order(order))

    if entry_notional < 1.0:
        if new_targets:
            print("Exposure or position limits leave less than $1 per new position; no buys submitted.")
    else:
        for symbol in new_targets[:available_slots]:
            order = MarketOrderRequest(
                symbol=symbol,
                notional=round(entry_notional, 2),
                side=OrderSide.BUY,
                type=OrderType.MARKET,
                time_in_force=TimeInForce.DAY,
            )
            submitted_orders.append(client.submit_order(order))

    if not submitted_orders:
        print("No order needed.")
    for submitted in submitted_orders:
        print(
            f"Paper order submitted: symbol={submitted.symbol}, "
            f"id={submitted.id}, status={submitted.status}"
        )


if __name__ == "__main__":
    main()
