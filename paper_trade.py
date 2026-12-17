"""Make one Q-learning decision using Alpaca's paper-trading account."""

import argparse
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from pathlib import Path

import pandas as pd

from paper_order_guard import DEFAULT_ORDER_DIRECTORY, PaperOrderGuard, PaperOrderGuardError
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
    amount = min(Decimal(str(per_order_cap)), Decimal(str(available_exposure)) / entries)
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_DOWN))


def is_new_completed_bar(symbol: str, timestamp: pd.Timestamp, last_seen: dict[str, pd.Timestamp]) -> bool:
    return symbol not in last_seen or timestamp > last_seen[symbol]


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
    parser.add_argument(
        "--duration-minutes",
        type=float,
        default=0.0,
        help="Keep checking for new completed bars for this many minutes (default: one decision)",
    )
    parser.add_argument(
        "--decision-interval-seconds",
        type=int,
        default=300,
        help="Wait this long between checks in continuous mode (default: 300 seconds)",
    )
    args = parser.parse_args()
    print("Trading mode: " + ("PAPER ORDERS" if args.submit_paper_order else "DRY RUN"), flush=True)
    if args.notional <= 0:
        parser.error("--notional must be positive")
    if args.max_exposure <= 0:
        parser.error("--max-exposure must be positive")
    if args.max_positions < 1:
        parser.error("--max-positions must be at least 1")
    if args.duration_minutes < 0:
        parser.error("--duration-minutes cannot be negative")
    if not 1 <= args.decision_interval_seconds <= 300:
        parser.error("--decision-interval-seconds must be between 1 and 300")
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
    client._retry = 0
    guard = None
    if args.submit_paper_order:
        guard = PaperOrderGuard(client, DEFAULT_ORDER_DIRECTORY)
        guard.reconcile()
    if args.require_market_open or args.submit_paper_order or args.duration_minutes:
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

    last_seen_bars: dict[str, pd.Timestamp] = {}
    deadline = time.monotonic() + args.duration_minutes * 60
    cycle_number = 0
    while True:
        if args.duration_minutes and time.monotonic() >= deadline:
            break
        if args.require_market_open or args.submit_paper_order or args.duration_minutes:
            if not client.get_clock().is_open:
                print("Alpaca reports the market is closed; ending the session.")
                break

        account = client.get_account()
        account_status = getattr(account.status, "value", account.status)
        if str(account_status).upper() != "ACTIVE" or account.trading_blocked or account.account_blocked:
            raise RuntimeError("Paper account is not active and available for trading.")
        pending_order = False
        if guard is not None:
            pending_order = guard.reconcile()
        positions = {position.symbol: position for position in client.get_all_positions()}
        for symbol, position in positions.items():
            try:
                quantity = float(position.qty)
            except (TypeError, ValueError):
                raise RuntimeError(f"Cannot determine position quantity for {symbol}.") from None
            if not math.isfinite(quantity):
                raise RuntimeError(f"Cannot determine position quantity for {symbol}.")
            if quantity < 0:
                raise RuntimeError(f"Unexpected short position in {symbol}; refusing to trade.")

        open_orders = client.get_orders(
            filter=GetOrdersRequest(status=QueryOrderStatus.OPEN)
        )
        pending_order = pending_order or bool(open_orders)
        if pending_order:
            print("Open account orders exist; skipping this decision cycle.")
        else:
            samples_by_symbol = {}
            signal_edges = {}
            for symbol in live_symbols:
                try:
                    samples = prepare_bars(
                        fetch_recent_bars(symbol, key, secret), require_next=False
                    )
                except (RuntimeError, ValueError):
                    print(f"Skipping {symbol}: market data unavailable or invalid.")
                    continue
                latest = samples.iloc[-1]
                if pd.Timestamp.now(tz="UTC") - latest["timestamp"] > pd.Timedelta(minutes=15):
                    print(f"Skipping {symbol}: most recent completed bar is stale.")
                    continue
                if not is_new_completed_bar(symbol, latest["timestamp"], last_seen_bars):
                    continue
                last_seen_bars[symbol] = latest["timestamp"]
                samples_by_symbol[symbol] = latest
                position = positions.get(symbol)
                current_state = int(float(position.qty) > 0) if position else 0
                values = agent.values(state_key(latest, current_state, agent.bins))
                if values[1] > values[0]:
                    signal_edges[symbol] = values[1] - values[0]

            if not samples_by_symbol:
                print("No new completed bars; no decision this cycle.")
            else:
                unmanaged_count = sum(symbol not in samples_by_symbol for symbol in positions)
                target_limit = max(0, args.max_positions - unmanaged_count)
                target_symbols = set(select_target_symbols(signal_edges, target_limit))
                current_exposure = 0.0
                for symbol, position in positions.items():
                    try:
                        position_value = float(position.market_value)
                    except (TypeError, ValueError) as exc:
                        raise RuntimeError(
                            f"Cannot determine current market value for {symbol}."
                        ) from exc
                    if not math.isfinite(position_value):
                        raise RuntimeError(f"Cannot determine current market value for {symbol}.")
                    current_exposure += abs(position_value)

                sell_symbols = sorted(
                    symbol for symbol in samples_by_symbol
                    if symbol in positions and symbol not in target_symbols
                )
                if sell_symbols and not args.manage_existing_position and args.submit_paper_order:
                    raise RuntimeError(
                        "The model wants to close positions in " + ", ".join(sell_symbols)
                        + "; confirm this is a dedicated bot account and enable position management."
                    )

                cycle_number += 1
                print(f"Decision cycle {cycle_number}; account mode: Alpaca paper trading")
                print(f"Model symbols: {len(symbols)}; eligible live symbols: {len(live_symbols)}")
                print(f"Fresh decisions: {len(samples_by_symbol)}; target long positions: {len(target_symbols)}")
                print(f"Current account exposure: ${current_exposure:.2f} / ${args.max_exposure:.2f}")
                if target_symbols:
                    print("Target longs: " + ", ".join(sorted(target_symbols)))
                if sell_symbols:
                    print("Target exits: " + ", ".join(sell_symbols))

                new_targets = [
                    symbol for symbol in sorted(
                        target_symbols, key=lambda item: (-signal_edges[item], item)
                    )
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
                else:
                    submitted_orders = []
                    for symbol in sell_symbols:
                        order = MarketOrderRequest(
                            symbol=symbol,
                            qty=float(positions[symbol].qty),
                            side=OrderSide.SELL,
                            type=OrderType.MARKET,
                            time_in_force=TimeInForce.DAY,
                        )
                        submitted = guard.submit(order, samples_by_symbol[symbol]["timestamp"].isoformat())
                        if submitted is not None:
                            submitted_orders.append(submitted)
                            if guard.reconcile():
                                pending_order = True
                                break

                    if not pending_order and entry_notional < 1.0:
                        if new_targets:
                            print("Exposure or position limits leave less than $1 per new position; no buys submitted.")
                    elif not pending_order:
                        for symbol in new_targets[:available_slots]:
                            order = MarketOrderRequest(
                                symbol=symbol,
                                notional=round(entry_notional, 2),
                                side=OrderSide.BUY,
                                type=OrderType.MARKET,
                                time_in_force=TimeInForce.DAY,
                            )
                            submitted = guard.submit(order, samples_by_symbol[symbol]["timestamp"].isoformat())
                            if submitted is not None:
                                submitted_orders.append(submitted)
                                if guard.reconcile():
                                    pending_order = True
                                    break

                    if not submitted_orders:
                        print("No order needed.")
                    for submitted in submitted_orders:
                        print(
                            f"Paper order submitted: symbol={submitted.symbol}, "
                            f"id={submitted.id}, status={submitted.status}"
                        )

        if not args.duration_minutes:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if pending_order:
            last_seen_bars.clear()
        time.sleep(min(5 if pending_order else args.decision_interval_seconds, remaining))

    if args.duration_minutes:
        print(f"Continuous session ended after {cycle_number} decision cycles.")


if __name__ == "__main__":
    try:
        main()
    except PaperOrderGuardError as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f"Paper trader stopped ({type(error).__name__}); check account and connectivity.", file=sys.stderr)
        sys.exit(1)
