import unittest

from paper_trade import validate_submission_readiness


class PaperTradeReadinessTests(unittest.TestCase):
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
