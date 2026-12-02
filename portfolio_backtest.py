"""Portfolio-level backtesting for pooled symbol models."""

import numpy as np
import pandas as pd


def backtest_pooled(
    agent,
    test_data: pd.DataFrame,
    transaction_cost_bps: float,
    max_positions: int,
    is_random_policy: bool = False,
):
    from q_learning import RandomPolicy, state_key

    if max_positions < 1:
        raise ValueError("max_positions must be at least one")

    costs_pct = transaction_cost_bps / 100
    symbols = sorted(test_data["symbol"].astype(str).unique())
    last_timestamp = test_data.groupby("session_date")["timestamp"].max()
    equity = 1.0
    buy_hold_equity = 1.0
    positions: set[str] = set()
    trade_equities: dict[str, float] = {}
    open_trades: dict[str, dict[str, object]] = {}
    trade_returns: list[float] = []
    trade_records: list[dict[str, object]] = []
    bar_records: list[dict[str, object]] = []
    daily_records: list[dict[str, object]] = []
    drawdown_records: list[dict[str, object]] = []
    daily_trade_counts: list[int] = []
    daily_returns: list[float] = []
    total_entries = 0
    total_exits = 0
    exposure_sum = 0.0
    session_date = None
    session_equity_before = equity
    session_entries = 0
    session_exits = 0
    peak_equity = 1.0
    max_drawdown = 0.0

    for timestamp, frame in test_data.sort_values(["timestamp", "symbol"]).groupby(
        "timestamp", sort=True
    ):
        current_date = frame.iloc[0]["session_date"]
        if current_date != session_date:
            session_date = current_date
            session_equity_before = equity
            session_entries = 0
            session_exits = 0

        rows = {str(row["symbol"]): row for _, row in frame.iterrows()}
        fixed_positions = positions.difference(rows)
        scores: dict[str, float] = {}
        for symbol, row in rows.items():
            current_state = int(symbol in positions)
            if is_random_policy:
                if agent.predict(row, current_state):
                    scores[symbol] = float(agent.rng.random())
            else:
                values = agent.values(state_key(row, current_state, agent.bins))
                if values[1] > values[0]:
                    scores[symbol] = values[1] - values[0]

        slots = max(0, max_positions - len(fixed_positions))
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        targets = fixed_positions.union(symbol for symbol, _ in ranked[:slots])
        old_weight = 1 / len(positions) if positions else 0.0
        new_weight = 1 / len(targets) if targets else 0.0
        turnover = sum(
            abs(
                (new_weight if symbol in targets else 0.0)
                - (old_weight if symbol in positions else 0.0)
            )
            for symbol in positions.union(targets)
        )

        entered = targets.difference(positions)
        exited = positions.difference(targets)
        for symbol in entered:
            total_entries += 1
            session_entries += 1
            trade_equities[symbol] = max(0.0, 1 - costs_pct / 100)
            open_trades[symbol] = {
                "symbol": symbol,
                "entry_timestamp": timestamp,
                "entry_equity": equity,
            }

        strategy_return = 0.0
        for symbol in targets:
            row = rows.get(symbol)
            if row is not None:
                symbol_return = float(row["next_return_pct"])
                strategy_return += new_weight * symbol_return
                if symbol in trade_equities:
                    trade_equities[symbol] *= max(0.0, 1 + symbol_return / 100)

        market_return = sum(
            float(row["next_return_pct"]) / len(symbols) for row in rows.values()
        )
        net_return = strategy_return - costs_pct * turnover
        equity *= max(0.0, 1 + net_return / 100)
        buy_hold_equity *= max(0.0, 1 + market_return / 100)

        for symbol in exited:
            total_exits += 1
            session_exits += 1
            trade_equities[symbol] *= max(0.0, 1 - costs_pct / 100)
            trade_return = (trade_equities.pop(symbol) - 1) * 100
            trade_returns.append(trade_return)
            trade_records.append({
                **open_trades.pop(symbol),
                "exit_timestamp": timestamp,
                "exit_equity": equity,
                "trade_return_pct": trade_return,
            })

        positions = set(targets)
        is_session_end = timestamp == last_timestamp.loc[current_date]
        if is_session_end and positions:
            equity *= max(0.0, 1 - costs_pct / 100)
            for symbol in sorted(positions):
                total_exits += 1
                session_exits += 1
                trade_equities[symbol] *= max(0.0, 1 - costs_pct / 100)
                trade_return = (trade_equities.pop(symbol) - 1) * 100
                trade_returns.append(trade_return)
                trade_records.append({
                    **open_trades.pop(symbol),
                    "exit_timestamp": timestamp,
                    "exit_equity": equity,
                    "trade_return_pct": trade_return,
                })
            positions.clear()

        exposure_sum += float(bool(targets))
        bar_records.append({
            "timestamp": timestamp,
            "symbol": "ALL",
            "action": int(bool(targets)),
            "position_count": len(targets),
            "reward_pct": net_return,
            "market_return_pct": market_return,
            "agent_equity": equity,
            "buy_hold_equity": buy_hold_equity,
        })
        peak_equity = max(peak_equity, equity)
        drawdown = (peak_equity - equity) / peak_equity * 100 if peak_equity else 0.0
        max_drawdown = max(max_drawdown, drawdown / 100)
        drawdown_records.append({"timestamp": timestamp, "drawdown_pct": drawdown})

        if is_session_end:
            daily_return = (equity / session_equity_before - 1) * 100
            daily_returns.append(daily_return)
            daily_trade_counts.append(session_entries)
            daily_records.append({
                "timestamp": current_date,
                "agent_equity": equity,
                "buy_hold_equity": buy_hold_equity,
                "daily_return_pct": daily_return,
                "session_entries": session_entries,
                "session_exits": session_exits,
            })

    winners = [value for value in trade_returns if value > 1e-12]
    losers = [value for value in trade_returns if value < -1e-12]
    gross_wins = sum(winners)
    gross_losses = abs(sum(losers))
    volatility = float(np.std(daily_returns, ddof=1)) if len(daily_returns) > 1 else 0.0
    sharpe = float(np.mean(daily_returns)) / volatility * np.sqrt(252) if volatility else 0.0
    sessions = len(daily_returns)
    return {
        "agent_return_pct": (equity - 1) * 100,
        "buy_hold_return_pct": (buy_hold_equity - 1) * 100,
        "sharpe_ratio": sharpe,
        "max_drawdown_pct": max_drawdown * 100,
        "trades": len(trade_returns),
        "entries": total_entries,
        "exits": total_exits,
        "winning_trades": len(winners),
        "losing_trades": len(losers),
        "breakeven_trades": len(trade_returns) - len(winners) - len(losers),
        "win_rate_pct": len(winners) / len(trade_returns) * 100 if trade_returns else 0.0,
        "average_trade_return_pct": float(np.mean(trade_returns)) if trade_returns else 0.0,
        "average_winning_trade_pct": float(np.mean(winners)) if winners else 0.0,
        "average_losing_trade_pct": float(np.mean(losers)) if losers else 0.0,
        "profit_factor": gross_wins / gross_losses if gross_losses else (float("inf") if gross_wins else 0.0),
        "sessions": sessions,
        "sessions_without_trades": sum(count == 0 for count in daily_trade_counts),
        "average_trades_per_session": total_entries / sessions if sessions else 0.0,
        "min_trades_per_session": min(daily_trade_counts, default=0),
        "max_trades_per_session": max(daily_trade_counts, default=0),
        "positive_sessions": sum(value > 1e-12 for value in daily_returns),
        "negative_sessions": sum(value < -1e-12 for value in daily_returns),
        "exposure_pct": exposure_sum / len(bar_records) * 100 if bar_records else 0.0,
        "daily_trade_counts": daily_trade_counts,
        "bars": len(test_data),
        "bar_records": bar_records,
        "daily_records": daily_records,
        "trade_records": trade_records,
        "drawdown_records": drawdown_records,
    }