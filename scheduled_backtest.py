"""Approximate the scheduled paper trader using historical five-minute bars."""

import numpy as np
import pandas as pd

from paper_trade import calculate_entry_notional, select_target_symbols
from q_learning import FEATURES, state_key


def scheduled_backtest(agent, bars, cost_bps=5.0, max_positions=10, min_edge=0.0,
                       min_entry_volume_ratio=None, min_market_return_pct=None):
    if (cost_bps < 0 or max_positions < 1 or min_edge < 0
            or (min_entry_volume_ratio is not None and min_entry_volume_ratio < 0)):
        raise ValueError("Costs and edge must be nonnegative and max_positions positive")
    data = bars.sort_values(["timestamp", "symbol"])
    symbols = sorted(data["symbol"].unique())
    if not symbols:
        raise ValueError("No bars to backtest")
    rate = cost_bps / 10000
    cash = 100.0
    holdings = {}
    last_prices = {}
    pending = {}
    trades = []
    entries = 0
    cost_total = 0.0
    turnover = 0.0
    peak = 100.0
    max_drawdown = 0.0
    equity_series = []
    baseline_cash = 100.0
    baseline_holdings = {}
    allocation = 100.0 / len(symbols)
    local_dates = data["timestamp"].dt.tz_convert("America/New_York").dt.date
    last_bar = data.groupby(local_dates)["timestamp"].max()
    decisions = 0
    known_states = 0
    nonzero_states = 0
    entry_signals = 0

    for timestamp, frame in data.groupby("timestamp", sort=True):
        rows = {row.symbol: row for row in frame.itertuples(index=False)}
        for symbol, row in rows.items():
            last_prices[symbol] = float(row.close)
            if symbol not in baseline_holdings:
                baseline_holdings[symbol] = allocation / (float(row.close) * (1 + rate))
                baseline_cash -= allocation

        for symbol in sorted(pending):
            order = pending[symbol]
            if symbol not in rows or timestamp != order["timestamp"] + pd.Timedelta(minutes=5):
                continue
            price = last_prices[symbol]
            fill_time = timestamp + pd.Timedelta(minutes=5)
            if order["side"] == "sell" and symbol in holdings:
                position = holdings.pop(symbol)
                proceeds = position["quantity"] * price
                fee = proceeds * rate
                cash += proceeds - fee
                turnover += proceeds
                cost_total += fee
                trades.append({
                    "symbol": symbol,
                    "entry_timestamp": position["timestamp"],
                    "exit_timestamp": fill_time,
                    "holding_hours": (fill_time - position["timestamp"]).total_seconds() / 3600,
                    "entry_market_return_12_pct": position["market_return"],
                    "entry_symbol_return_12_pct": position["symbol_return"],
                    "entry_volatility_12_pct": position["volatility"],
                    "gross_return_pct": (price / position["price"] - 1) * 100,
                    "net_return_pct": ((proceeds - fee) / position["spent"] - 1) * 100,
                })
            elif order["side"] == "buy" and symbol not in holdings:
                spent = min(order["notional"], cash)
                if spent < 1:
                    continue
                quantity = spent / (price * (1 + rate))
                fee = spent - quantity * price
                cash -= spent
                turnover += quantity * price
                cost_total += fee
                entries += 1
                holdings[symbol] = {"quantity": quantity, "price": price, "spent": spent,
                                    "timestamp": fill_time, "market_return": order["market_return"],
                                    "symbol_return": order["symbol_return"],
                                    "volatility": order["volatility"]}
        pending = {}

        equity = cash + sum(position["quantity"] * last_prices[symbol]
                            for symbol, position in holdings.items())
        invested = sum(position["quantity"] * last_prices[symbol]
                       for symbol, position in holdings.items())
        baseline_equity = baseline_cash + sum(quantity * last_prices[symbol]
                                               for symbol, quantity in baseline_holdings.items())
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, (peak - equity) / peak * 100)
        equity_series.append({"timestamp": timestamp + pd.Timedelta(minutes=5), "equity": equity,
                              "buy_hold_equity": baseline_equity,
                              "positions": len(holdings),
                              "exposure_pct": invested / equity * 100 if equity > 0 else 0.0})

        decision_time = timestamp + pd.Timedelta(minutes=5)
        if decision_time.hour % 2 or decision_time.minute not in (0, 5, 10):
            continue
        local_time = decision_time.tz_convert("America/New_York")
        if (local_time.hour * 60 + local_time.minute < 570
                or local_time.hour * 60 + local_time.minute >= 960
                or timestamp >= last_bar.loc[local_time.date()]):
            continue
        fresh = {symbol: row for symbol, row in rows.items()
                 if all(pd.notna(getattr(row, feature)) for feature in FEATURES)}
        market_return = (sum(row.return_12_pct for row in fresh.values()) / len(fresh)
                 if fresh else 0.0)
        edges = {}
        for symbol, row in fresh.items():
            key = state_key(row._asdict(), int(symbol in holdings), agent.bins)
            decisions += 1
            known_states += int(key in agent.q_values)
            values = agent.q_values.get(key, [0.0, 0.0])
            nonzero_states += int(any(value != 0 for value in values))
            edge = values[1] - values[0]
            volume = getattr(row, "volume_ratio_12", float("nan"))
            volume_allowed = (symbol in holdings or min_entry_volume_ratio is None
                              or (pd.notna(volume) and volume >= min_entry_volume_ratio))
            market_allowed = (symbol in holdings or min_market_return_pct is None
                              or market_return >= min_market_return_pct)
            if volume_allowed and market_allowed and edge > (0.0 if symbol in holdings else min_edge):
                edges[symbol] = edge
                entry_signals += int(symbol not in holdings)
        unmanaged = len(set(holdings) - set(fresh))
        targets = set(select_target_symbols(edges, max(0, max_positions - unmanaged)))
        exposure = sum(position["quantity"] * last_prices[symbol]
                       for symbol, position in holdings.items())
        new_targets = [symbol for symbol in select_target_symbols(edges, max_positions)
                       if symbol in targets and symbol not in holdings]
        slots = max(0, max_positions - len(holdings))
        notional = calculate_entry_notional(max(0.0, 100.0 - exposure), len(new_targets), slots, 100.0)
        for symbol in sorted(set(holdings).intersection(fresh) - targets):
            pending[symbol] = {"side": "sell", "timestamp": timestamp}
        if notional >= 1:
            for symbol in new_targets[:slots]:
                row = fresh[symbol]
                pending[symbol] = {"side": "buy", "timestamp": timestamp,
                                   "notional": round(notional, 2),
                                   "market_return": market_return,
                                   "symbol_return": row.return_12_pct,
                                   "volatility": row.volatility_12_pct}

    equity_frame = pd.DataFrame(equity_series)
    session_dates = equity_frame["timestamp"].dt.tz_convert("America/New_York").dt.date
    daily_equity = equity_frame.groupby(session_dates, sort=True)["equity"].last()
    daily_returns = daily_equity / daily_equity.shift(1, fill_value=100.0) - 1
    daily_volatility = float(daily_returns.std(ddof=1)) if len(daily_returns) > 1 else 0.0
    sharpe = float(daily_returns.mean()) / daily_volatility * np.sqrt(252) if daily_volatility else 0.0
    net_trade_returns = [trade["net_return_pct"] for trade in trades]
    wins = [value for value in net_trade_returns if value > 1e-12]
    losses = [value for value in net_trade_returns if value < -1e-12]
    gross_wins = sum(wins)
    gross_losses = abs(sum(losses))
    return {"return_pct": equity - 100, "cash_return_pct": 0.0,
            "buy_hold_return_pct": baseline_equity - 100,
            "annualized_return_pct": ((equity / 100) ** (252 / len(daily_equity)) - 1) * 100,
            "sharpe_ratio": sharpe,
            "max_drawdown_pct": max_drawdown, "entries": entries,
            "completed_trades": len(trades),
            "win_rate_pct": len(wins) / len(trades) * 100 if trades else 0.0,
            "profit_factor": gross_wins / gross_losses if gross_losses else (float("inf") if gross_wins else 0.0),
            "exposure_pct": float(equity_frame["exposure_pct"].mean()),
            "open_positions": len(holdings), "cost_dollars": cost_total,
            "turnover_dollars": turnover, "decisions": decisions,
            "known_state_pct": known_states / decisions * 100 if decisions else 0.0,
            "nonzero_state_pct": nonzero_states / decisions * 100 if decisions else 0.0,
            "entry_signals": entry_signals, "trades": trades, "equity": equity_series}