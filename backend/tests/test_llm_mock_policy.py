import unittest

from app.services.llm.errors import ErrorClass
from app.services.llm.mock_policy import (
    MockDecision,
    evaluate_mock_eligibility,
    ELIGIBLE_CLASSES,
    HARD_BLOCK_CLASSES,
)


def _att(provider, error_class, outcome="failed", model="m"):
    return {"provider": provider, "model": model,
            "error_class": error_class, "outcome": outcome}


class TestHardBlockClasses(unittest.TestCase):
    def test_bad_request_anywhere_blocks(self):
        d = evaluate_mock_eligibility([
            _att("openai", ErrorClass.BAD_REQUEST.value),
            _att("other", ErrorClass.TRANSIENT.value),
        ])
        self.assertFalse(d.allowed)
        self.assertIn("BAD_REQUEST", d.blocking_error_classes)

    def test_unknown_anywhere_blocks(self):
        d = evaluate_mock_eligibility([
            _att("openai", ErrorClass.UNKNOWN.value),
            _att("other", ErrorClass.RATE_LIMITED.value),
        ])
        self.assertFalse(d.allowed)
        self.assertIn("UNKNOWN", d.blocking_error_classes)

    def test_hard_block_beats_eligible_regardless_of_order(self):
        # Eligible first, hard-block last -> still blocked.
        d = evaluate_mock_eligibility([
            _att("a", ErrorClass.TRANSIENT.value),
            _att("b", ErrorClass.BAD_REQUEST.value),
        ])
        self.assertFalse(d.allowed)


class TestAuthProviderScope(unittest.TestCase):
    def test_auth_only_blocks(self):
        d = evaluate_mock_eligibility([_att("openai", ErrorClass.AUTH.value)])
        self.assertFalse(d.allowed)
        self.assertEqual(d.provider_auth_failures, ["openai"])
        self.assertEqual(d.eligible_failure_classes, [])

    def test_auth_on_multiple_providers_only_blocks(self):
        d = evaluate_mock_eligibility([
            _att("openai", ErrorClass.AUTH.value),
            _att("azure", ErrorClass.AUTH.value),
        ])
        self.assertFalse(d.allowed)
        self.assertEqual(d.provider_auth_failures, ["azure", "openai"])  # sorted

    def test_auth_plus_other_provider_eligible_allows(self):
        d = evaluate_mock_eligibility([
            _att("openai", ErrorClass.AUTH.value),
            _att("other", ErrorClass.TRANSIENT.value),
        ])
        self.assertTrue(d.allowed)
        self.assertEqual(d.provider_auth_failures, ["openai"])
        self.assertEqual(d.eligible_failure_classes, ["TRANSIENT"])


class TestEligibleClasses(unittest.TestCase):
    def test_model_not_found_plus_transient_allows(self):
        d = evaluate_mock_eligibility([
            _att("openai", ErrorClass.MODEL_NOT_FOUND.value),
            _att("openai", ErrorClass.TRANSIENT.value),
        ])
        self.assertTrue(d.allowed)
        self.assertEqual(d.eligible_failure_classes, ["MODEL_NOT_FOUND", "TRANSIENT"])

    def test_rate_limited_plus_transient_allows(self):
        d = evaluate_mock_eligibility([
            _att("openai", ErrorClass.RATE_LIMITED.value),
            _att("openai", ErrorClass.TRANSIENT.value),
        ])
        self.assertTrue(d.allowed)
        self.assertEqual(d.eligible_failure_classes, ["RATE_LIMITED", "TRANSIENT"])

    def test_single_eligible_allows(self):
        self.assertTrue(evaluate_mock_eligibility(
            [_att("openai", ErrorClass.MODEL_NOT_FOUND.value)]).allowed)


class TestBlockedSkipsIgnored(unittest.TestCase):
    def test_blocked_attempts_carry_no_signal(self):
        # A breaker-blocked skip has error_class=None and must not affect the
        # decision either way.
        d = evaluate_mock_eligibility([
            _att("openai", ErrorClass.AUTH.value),
            {"provider": "openai", "model": "m2", "error_class": None, "outcome": "blocked"},
        ])
        self.assertFalse(d.allowed)  # AUTH-only; the blocked skip adds nothing

    def test_empty_history_blocks(self):
        d = evaluate_mock_eligibility([])
        self.assertFalse(d.allowed)
        self.assertEqual(d.eligible_failure_classes, [])


class TestDeterminism(unittest.TestCase):
    def test_same_history_same_decision(self):
        history = [
            _att("openai", ErrorClass.AUTH.value),
            _att("other", ErrorClass.MODEL_NOT_FOUND.value),
            _att("third", ErrorClass.TRANSIENT.value),
        ]
        d1 = evaluate_mock_eligibility(history)
        d2 = evaluate_mock_eligibility(list(history))
        self.assertEqual(d1, d2)  # frozen dataclass equality


class TestMockDecisionShape(unittest.TestCase):
    def test_decision_exposes_required_fields(self):
        d = evaluate_mock_eligibility([_att("openai", ErrorClass.TRANSIENT.value)])
        for attr in ("allowed", "reason", "blocking_error_classes",
                     "provider_auth_failures", "eligible_failure_classes"):
            self.assertTrue(hasattr(d, attr), attr)
        self.assertIsInstance(d, MockDecision)


if __name__ == "__main__":
    unittest.main()
