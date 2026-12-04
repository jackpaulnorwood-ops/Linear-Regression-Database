"""Read account-level performance and recent fills from Alpaca paper trading."""

import argparse
import json
import os
from datetime import datetime, timezone

from alpaca.common.enums import Sort
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import QueryOrderStatus
from alpaca.trading.requests import GetOrdersRequest, GetPortfolioHistoryRequest


def build_report(client, period="1M"):
    account = client.get_account()
    positions = client.get_all_positions()
    history = client.get_portfolio_history(GetPortfolioHistoryRequest(period=period, timeframe="1D"))
    orders = client.get_orders(filter=GetOrdersRequest(
        status=QueryOrderStatus.CLOSED, limit=100, direction=Sort.DESC
    ))
    latest = next((index for index in range(len(history.timestamp) - 1, -1, -1)
                   if history.equity[index] is not None), None)
    return {
        "as_of_utc": datetime.now(timezone.utc).isoformat(),
        "account_equity": float(account.equity),
        "account_cash": float(account.cash),
        "history_period": period,
        "history_as_of_utc": (datetime.fromtimestamp(history.timestamp[latest], timezone.utc).isoformat()
                              if latest is not None else None),
        "history_profit_loss": (history.profit_loss[latest] if latest is not None else None),
        "history_profit_loss_pct": (history.profit_loss_pct[latest] * 100
                                    if latest is not None and history.profit_loss_pct[latest] is not None else None),
        "positions": [{"symbol": position.symbol, "quantity": float(position.qty),
                       "market_value": float(position.market_value),
                       "unrealized_profit_loss": float(position.unrealized_pl)}
                      for position in positions],
        "recent_filled_orders": [{"symbol": order.symbol, "side": str(order.side.value),
                                  "filled_quantity": float(order.filled_qty),
                                  "filled_average_price": float(order.filled_avg_price),
                                  "filled_at": order.filled_at.isoformat() if order.filled_at else None}
                                 for order in orders
                                 if order.filled_qty and float(order.filled_qty) > 0
                                 and order.filled_avg_price is not None],
        "note": "Account-level history includes all activity and cash flows; it is not a $100 strategy return. Recent fills are limited to the latest 100 closed orders.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--period", choices=("1M", "3M", "1A", "all"), default="1M")
    args = parser.parse_args()
    key = os.environ.get("APCA_API_KEY_ID")
    secret = os.environ.get("APCA_API_SECRET_KEY")
    if not key or not secret:
        parser.error("Set APCA_API_KEY_ID and APCA_API_SECRET_KEY in your environment")
    client = TradingClient(key, secret, paper=True)
    print(json.dumps(build_report(client, args.period), indent=2))


if __name__ == "__main__":
    main()