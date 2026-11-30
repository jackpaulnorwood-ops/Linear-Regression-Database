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
        for enabled in (None, "false", " true "):
            with self.subTest(enabled=enabled):
                if enabled == " true ":
                    validate_submission_readiness({"paper_ready": True}, enabled)
                else:
                    with self.assertRaisesRegex(RuntimeError, "PAPER_TRADING_ENABLED"):
                        validate_submission_readiness({"paper_ready": True}, enabled)

    def test_allows_approved_model_when_enabled(self):
        validate_submission_readiness({"paper_ready": True}, "TRUE")


if __name__ == "__main__":
    unittest.main()
