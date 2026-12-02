import unittest

import pandas as pd

from paper_trade import (
    calculate_entry_notional,
    is_new_completed_bar,
    select_target_symbols,
    validate_submission_readiness,
)


class PaperTradeReadinessTests(unittest.TestCase):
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
