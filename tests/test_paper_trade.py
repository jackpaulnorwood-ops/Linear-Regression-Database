import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from alpaca.common.exceptions import APIError
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, TimeInForce
from alpaca.trading.requests import MarketOrderRequest
from requests import HTTPError, Response

import paper_trade
from paper_order_guard import PaperOrderGuard
from paper_report import build_report
from paper_trade import (
    calculate_entry_notional,
    is_new_completed_bar,
    select_target_symbols,
    validate_submission_readiness,
)


class PaperTradeReadinessTests(unittest.TestCase):
    def test_sdk_order_submission_does_not_retry_504_when_disabled(self):
        client = TradingClient("test", "test", paper=True)
        client._retry = 0
        response = Response()
        response.status_code = 504
        response._content = b'{"code":504,"message":"gateway timeout"}'
        order = MarketOrderRequest(symbol="AAPL", notional=10, side=OrderSide.BUY,
                                   time_in_force=TimeInForce.DAY)
        with patch.object(client._session, "request", return_value=response) as request:
            with self.assertRaises(APIError):
                client.submit_order(order)
        request.assert_called_once()

    def test_order_guard_never_submits_without_order_history(self):
        client = unittest.mock.Mock()
        client.get_order_by_client_id.side_effect = ConnectionError()
        order = MarketOrderRequest(symbol="AAPL", notional=10, side=OrderSide.BUY,
                                   time_in_force=TimeInForce.DAY)
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "order history"):
                PaperOrderGuard(client, Path(directory)).submit(order, "2026-12-17T15:00:00+00:00")
        client.submit_order.assert_not_called()

    def test_order_guard_persists_intent_and_prevents_duplicate_submission(self):
        response = Response()
        response.status_code = 404
        not_found = APIError('{"code":404,"message":"not found"}', HTTPError(response=response))
        client = unittest.mock.Mock()
        client.get_order_by_client_id.side_effect = not_found
        client.submit_order.return_value = SimpleNamespace(id="order-1", status="accepted")
        order = MarketOrderRequest(symbol="AAPL", notional=10, side=OrderSide.BUY,
                                   time_in_force=TimeInForce.DAY)
        with TemporaryDirectory() as directory:
            guard = PaperOrderGuard(client, Path(directory))
            guard.submit(order, "2026-12-17T15:00:00+00:00")
            self.assertIsNone(guard.submit(order, "2026-12-17T15:00:00+00:00"))
            self.assertEqual(len(list(Path(directory).glob("*.intent"))), 1)
            self.assertEqual(len(list(Path(directory).glob("*.confirmed"))), 1)
        client.submit_order.assert_called_once()

    def test_order_guard_halts_after_unknown_submission_and_recovers(self):
        response = Response()
        response.status_code = 404
        not_found = APIError('{"code":404,"message":"not found"}', HTTPError(response=response))
        client = unittest.mock.Mock()
        client.get_order_by_client_id.side_effect = not_found
        client.submit_order.side_effect = TimeoutError()
        order = MarketOrderRequest(symbol="AAPL", notional=10, side=OrderSide.BUY,
                                   time_in_force=TimeInForce.DAY)
        with TemporaryDirectory() as directory:
            guard = PaperOrderGuard(client, Path(directory))
            with self.assertRaisesRegex(RuntimeError, "uncertain outcome"):
                guard.submit(order, "2026-12-17T15:00:00+00:00")
            with self.assertRaisesRegex(RuntimeError, "uncertain outcome"):
                guard.reconcile()
            client.get_order_by_client_id.side_effect = None
            client.get_order_by_client_id.return_value = SimpleNamespace(id="order-1", status="filled")
            PaperOrderGuard(client, Path(directory)).reconcile()
            self.assertEqual(len(list(Path(directory).glob("*.confirmed"))), 1)
        client.submit_order.assert_called_once()

    def test_manual_absence_reconciliation_retains_duplicate_record(self):
        response = Response()
        response.status_code = 404
        not_found = APIError('{"code":404,"message":"not found"}', HTTPError(response=response))
        client = unittest.mock.Mock()
        client.get_order_by_client_id.side_effect = not_found
        client.submit_order.side_effect = TimeoutError()
        order = MarketOrderRequest(symbol="AAPL", notional=10, side=OrderSide.BUY,
                                   time_in_force=TimeInForce.DAY)
        with TemporaryDirectory() as directory:
            guard = PaperOrderGuard(client, Path(directory))
            with self.assertRaises(RuntimeError):
                guard.submit(order, "2026-12-17T15:00:00+00:00")
            guard.acknowledge_absent(order.client_order_id)
            guard.reconcile()
            self.assertIsNone(guard.submit(order, "2026-12-17T15:00:00+00:00"))
        client.submit_order.assert_called_once()

    def test_order_guard_reports_pending_until_order_is_terminal(self):
        response = Response()
        response.status_code = 404
        not_found = APIError('{"code":404,"message":"not found"}', HTTPError(response=response))
        client = unittest.mock.Mock()
        client.get_order_by_client_id.side_effect = not_found
        client.submit_order.return_value = SimpleNamespace(id="order-1", status="accepted")
        order = MarketOrderRequest(symbol="AAPL", notional=10, side=OrderSide.BUY,
                                   time_in_force=TimeInForce.DAY)
        with TemporaryDirectory() as directory:
            guard = PaperOrderGuard(client, Path(directory))
            guard.submit(order, "2026-12-17T15:00:00+00:00")
            client.get_order_by_client_id.side_effect = None
            client.get_order_by_client_id.return_value = SimpleNamespace(id="order-1", status="accepted")
            self.assertTrue(guard.reconcile())
            client.get_order_by_client_id.return_value.status = "filled"
            self.assertFalse(guard.reconcile())
        client.submit_order.assert_called_once()

    def test_paper_report_reads_account_without_submitting_orders(self):
        client = unittest.mock.Mock()
        client.get_account.return_value = SimpleNamespace(equity="101", cash="51")
        client.get_all_positions.return_value = [SimpleNamespace(
            symbol="AAPL", qty="0.5", market_value="50", unrealized_pl="1")]
        client.get_portfolio_history.return_value = SimpleNamespace(
            timestamp=[100, 200], equity=[100, 101], profit_loss=[0, 1],
            profit_loss_pct=[0, 0.01])
        client.get_orders.return_value = [SimpleNamespace(
            symbol="AAPL", side=OrderSide.BUY, filled_qty="0.5",
            filled_avg_price="98", filled_at=None)]

        report = build_report(client)

        self.assertEqual(report["history_profit_loss_pct"], 1.0)
        self.assertEqual(report["positions"][0]["market_value"], 50.0)
        self.assertEqual(report["recent_filled_orders"][0]["side"], "buy")
        client.submit_order.assert_not_called()

    def test_paper_report_handles_empty_history(self):
        client = unittest.mock.Mock()
        client.get_account.return_value = SimpleNamespace(equity="100", cash="100")
        client.get_all_positions.return_value = []
        client.get_orders.return_value = []
        client.get_portfolio_history.return_value = SimpleNamespace(
            timestamp=[], equity=[], profit_loss=[], profit_loss_pct=[])
        report = build_report(client)
        self.assertIsNone(report["history_profit_loss_pct"])
        self.assertEqual(report["recent_filled_orders"], [])
        client.submit_order.assert_not_called()

    def test_paper_session_can_buy_then_sell_same_day(self):
        now = pd.Timestamp.now(tz="UTC").floor("5min")
        bars = [
            pd.DataFrame({"timestamp": [now - pd.Timedelta(minutes=10)]}),
            pd.DataFrame({"timestamp": [now - pd.Timedelta(minutes=5)]}),
        ]
        position = SimpleNamespace(symbol="AAPL", qty="1", market_value="100")
        asset = SimpleNamespace(
            symbol="AAPL", name="Apple Inc.", tradable=True,
            exchange="NASDAQ", asset_class="us_equity",
        )
        agent = SimpleNamespace(bins={}, values=unittest.mock.Mock(side_effect=[[0, 1], [1, 0]]))
        arguments = [
            "paper_trade.py", "--submit-paper-order", "--manage-existing-position",
            "--duration-minutes", "0.05", "--decision-interval-seconds", "1",
        ]
        with (
            patch("sys.argv", arguments),
            patch.dict("os.environ", {
                "APCA_API_KEY_ID": "test", "APCA_API_SECRET_KEY": "test",
                "PAPER_TRADING_ENABLED": "true",
            }),
            patch("paper_trade.QLearningAgent.load", return_value=(agent, {
                "symbol": "AAPL", "paper_ready": True,
            })),
            patch("alpaca.trading.client.TradingClient") as client_class,
            patch("paper_trade.PaperOrderGuard") as guard_class,
            patch("paper_trade.fetch_recent_bars", return_value=pd.DataFrame()),
            patch("paper_trade.prepare_bars", side_effect=bars),
            patch("paper_trade.state_key", return_value="state"),
            patch("paper_trade.time.monotonic", side_effect=[0, 0, 0, 1, 1, 3]),
            patch("paper_trade.time.sleep"),
        ):
            client = client_class.return_value
            client.get_clock.return_value = SimpleNamespace(is_open=True)
            client.get_account.return_value = SimpleNamespace(
                status="ACTIVE", trading_blocked=False, account_blocked=False)
            client.get_all_assets.return_value = [asset]
            client.get_all_positions.side_effect = [[], [position]]
            client.get_orders.return_value = []
            guard_class.return_value.reconcile.return_value = False
            guard_class.return_value.submit.side_effect = [
                SimpleNamespace(symbol="AAPL", id="buy", status="filled"),
                SimpleNamespace(symbol="AAPL", id="sell", status="filled"),
            ]

            paper_trade.main()

        client_class.assert_called_once_with("test", "test", paper=True)
        self.assertEqual(client._retry, 0)
        orders = [call.args[0] for call in guard_class.return_value.submit.call_args_list]
        self.assertEqual([order.side for order in orders], [OrderSide.BUY, OrderSide.SELL])
        self.assertTrue(all(order.symbol == "AAPL" for order in orders))
        self.assertTrue(all(order.time_in_force == TimeInForce.DAY for order in orders))
        self.assertEqual(orders[1].qty, 1)

    def test_paper_session_resumes_after_pending_order_using_fresh_exposure(self):
        response = Response()
        response.status_code = 404
        not_found = APIError('{"code":404,"message":"not found"}', HTTPError(response=response))
        now = pd.Timestamp.now(tz="UTC").floor("5min") - pd.Timedelta(minutes=5)
        bars = pd.DataFrame({"timestamp": [now]})
        assets = [SimpleNamespace(symbol=symbol, name="Company", tradable=True,
                                  exchange="NASDAQ", asset_class="us_equity")
                  for symbol in ("AAPL", "MSFT")]
        agent = SimpleNamespace(bins={}, values=unittest.mock.Mock(return_value=[0, 1]))
        clock = SimpleNamespace(elapsed=0.0)
        arguments = ["paper_trade.py", "--submit-paper-order", "--manage-existing-position",
                     "--duration-minutes", "0.2", "--decision-interval-seconds", "5"]
        with (
            TemporaryDirectory() as directory,
            patch("sys.argv", arguments),
            patch.dict("os.environ", {"APCA_API_KEY_ID": "test", "APCA_API_SECRET_KEY": "test",
                                      "PAPER_TRADING_ENABLED": "true"}),
            patch("paper_trade.DEFAULT_ORDER_DIRECTORY", Path(directory)),
            patch("paper_trade.QLearningAgent.load", return_value=(agent, {
                "symbol": "AAPL+MSFT", "paper_ready": True,
            })),
            patch("alpaca.trading.client.TradingClient") as client_class,
            patch("paper_trade.fetch_recent_bars", return_value=pd.DataFrame()),
            patch("paper_trade.prepare_bars", return_value=bars),
            patch("paper_trade.state_key", return_value="state"),
            patch("paper_trade.time.monotonic", side_effect=lambda: clock.elapsed),
            patch("paper_trade.time.sleep", side_effect=lambda seconds: setattr(clock, "elapsed", clock.elapsed + seconds)),
        ):
            client = client_class.return_value
            client.get_clock.return_value = SimpleNamespace(is_open=True)
            client.get_account.return_value = SimpleNamespace(
                status="ACTIVE", trading_blocked=False, account_blocked=False)
            client.get_all_assets.return_value = assets
            client.get_all_positions.side_effect = [
                [], [SimpleNamespace(symbol="AAPL", qty="0.4", market_value="20")],
                [SimpleNamespace(symbol="AAPL", qty="1", market_value="50")],
            ]
            client.get_orders.return_value = []
            client.get_order_by_client_id.side_effect = [
                not_found, SimpleNamespace(id="buy-1", status="new"),
                SimpleNamespace(id="buy-1", status="partially_filled"),
                SimpleNamespace(id="buy-1", status="filled"), not_found,
            ]
            client.submit_order.side_effect = [
                SimpleNamespace(symbol="AAPL", id="buy-1", status="new"),
                SimpleNamespace(symbol="MSFT", id="buy-2", status="filled"),
            ]
            paper_trade.main()

        orders = [call.args[0] for call in client.submit_order.call_args_list]
        self.assertEqual([order.symbol for order in orders], ["AAPL", "MSFT"])
        self.assertEqual([order.notional for order in orders], [50, 50])
        self.assertEqual(client.get_all_positions.call_count, 3)

    def test_continuous_mode_only_processes_new_completed_bars(self):
        timestamp = pd.Timestamp("2026-12-02T15:00:00Z")
        last_seen = {"AAPL": timestamp}

        self.assertFalse(is_new_completed_bar("AAPL", timestamp, last_seen))
        self.assertTrue(
            is_new_completed_bar("AAPL", timestamp + pd.Timedelta(minutes=5), last_seen)
        )
        self.assertTrue(is_new_completed_bar("MSFT", timestamp, last_seen))

    def test_targets_are_ranked_and_limited(self):
        self.assertEqual(
            select_target_symbols({"AAPL": 0.1, "MSFT": 0.5, "NVDA": -0.1}, 1),
            ["MSFT"],
        )

    def test_entry_notional_respects_available_exposure_and_slots(self):
        self.assertEqual(calculate_entry_notional(100.0, 8, 10, 100.0), 12.5)
        self.assertEqual(calculate_entry_notional(100.0, 8, 4, 100.0), 25.0)
        self.assertEqual(calculate_entry_notional(0.5, 1, 1, 100.0), 0.5)
        self.assertEqual(calculate_entry_notional(100.0, 1, 0, 100.0), 0.0)
        self.assertEqual(calculate_entry_notional(100.0, 6, 6, 100.0), 16.66)

    def test_requires_model_approval(self):
        with self.assertRaisesRegex(RuntimeError, "Awaiting validation"):
            validate_submission_readiness(
                {
                    "paper_ready": False,
                    "paper_ready_reason": "Awaiting validation",
                },
                "true",
            )

    def test_requires_explicit_enable_flag(self):
        for enabled in (None, "false", "  "):
            with self.subTest(enabled=enabled):
                with self.assertRaisesRegex(RuntimeError, "PAPER_TRADING_ENABLED"):
                    validate_submission_readiness({"paper_ready": True}, enabled)

    def test_allows_approved_model_when_enabled(self):
        validate_submission_readiness({"paper_ready": True}, " TRUE ")

    def test_unvalidated_model_requires_explicit_experiment_opt_in(self):
        models = (
            {},
            {"paper_ready": False, "paper_ready_reason": "validation pending"},
        )
        for model in models:
            with self.subTest(model=model):
                with self.assertRaisesRegex(RuntimeError, "not approved"):
                    validate_submission_readiness(model, "true")

                validate_submission_readiness(model, "true", allow_unvalidated=True)

    def test_experiment_opt_in_does_not_bypass_enable_flag(self):
        with self.assertRaisesRegex(RuntimeError, "PAPER_TRADING_ENABLED"):
            validate_submission_readiness(
                {"paper_ready": False}, "false", allow_unvalidated=True
            )


if __name__ == "__main__":
    unittest.main()
