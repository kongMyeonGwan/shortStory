import unittest

from app.services.llm.breaker import BreakerState, CircuitBreaker
from app.services.llm.errors import ErrorClass


class _Clock:
    """Manually advanced monotonic clock for deterministic breaker tests."""
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class TestTransientPolicy(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.cb = CircuitBreaker(cooldown_seconds=120.0, clock=self.clock)

    def test_transient_opens_after_three_consecutive(self):
        self.assertTrue(self.cb.is_available("openai", "gpt-4o"))
        for _ in range(2):
            self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.assertTrue(self.cb.is_available("openai", "gpt-4o"))  # still closed after 2
        self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.assertFalse(self.cb.is_available("openai", "gpt-4o"))  # open after 3

    def test_transient_is_provider_model_scoped(self):
        for _ in range(3):
            self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.assertFalse(self.cb.is_available("openai", "gpt-4o"))
        # A different model on the same provider is unaffected.
        self.assertTrue(self.cb.is_available("openai", "gpt-4.1"))

    def test_success_resets_counter(self):
        self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.cb.record_success("openai", "gpt-4o")
        self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.assertTrue(self.cb.is_available("openai", "gpt-4o"))  # counter was reset

    def test_cooldown_then_half_open_then_recover(self):
        for _ in range(3):
            self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.assertFalse(self.cb.is_available("openai", "gpt-4o"))
        self.clock.advance(119)
        self.assertFalse(self.cb.is_available("openai", "gpt-4o"))  # still cooling
        self.clock.advance(2)  # total 121 > 120
        self.assertTrue(self.cb.is_available("openai", "gpt-4o"))    # half-open -> available
        self.assertEqual(self.cb.breaker_state("openai", "gpt-4o"), BreakerState.HALF_OPEN)
        self.cb.record_success("openai", "gpt-4o")
        self.assertEqual(self.cb.breaker_state("openai", "gpt-4o"), BreakerState.CLOSED)

    def test_half_open_failure_reopens(self):
        for _ in range(3):
            self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.clock.advance(121)
        self.assertEqual(self.cb.breaker_state("openai", "gpt-4o"), BreakerState.HALF_OPEN)
        self.cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)  # single failure
        self.assertFalse(self.cb.is_available("openai", "gpt-4o"))         # reopened immediately


class TestModelNotFoundPolicy(unittest.TestCase):
    def test_first_detection_excludes_model_immediately(self):
        cb = CircuitBreaker(clock=_Clock())
        cb.record_failure("openai", "gpt-4o", ErrorClass.MODEL_NOT_FOUND)
        self.assertFalse(cb.is_available("openai", "gpt-4o"))
        # Other models on same provider unaffected.
        self.assertTrue(cb.is_available("openai", "gpt-4.1"))

    def test_not_found_cooldown_is_effectively_permanent(self):
        clock = _Clock()
        cb = CircuitBreaker(cooldown_seconds=120.0, clock=clock)
        cb.record_failure("openai", "gpt-4o", ErrorClass.MODEL_NOT_FOUND)
        clock.advance(3600)  # an hour — normal cooldown would have elapsed
        self.assertFalse(cb.is_available("openai", "gpt-4o"))


class TestAuthAndRateLimitPolicy(unittest.TestCase):
    def test_auth_blocks_whole_provider_immediately(self):
        cb = CircuitBreaker(clock=_Clock())
        cb.record_failure("openai", "gpt-4o", ErrorClass.AUTH)
        # Every model of that provider is blocked.
        self.assertFalse(cb.is_available("openai", "gpt-4o"))
        self.assertFalse(cb.is_available("openai", "gpt-4.1"))
        # A different provider is fine.
        self.assertTrue(cb.is_available("elevenlabs", "eleven_flash_v2_5"))

    def test_rate_limited_cools_down_whole_provider(self):
        clock = _Clock()
        cb = CircuitBreaker(cooldown_seconds=120.0, clock=clock)
        cb.record_failure("openai", "gpt-4o", ErrorClass.RATE_LIMITED)
        self.assertFalse(cb.is_available("openai", "gpt-4.1"))  # provider-wide
        clock.advance(121)
        self.assertTrue(cb.is_available("openai", "gpt-4.1"))   # recovered after cooldown


class TestNonOpeningPolicies(unittest.TestCase):
    def test_bad_request_never_opens(self):
        cb = CircuitBreaker(clock=_Clock())
        for _ in range(10):
            cb.record_failure("openai", "gpt-4o", ErrorClass.BAD_REQUEST)
        self.assertTrue(cb.is_available("openai", "gpt-4o"))

    def test_unknown_never_opens(self):
        cb = CircuitBreaker(clock=_Clock())
        for _ in range(10):
            cb.record_failure("openai", "gpt-4o", ErrorClass.UNKNOWN)
        self.assertTrue(cb.is_available("openai", "gpt-4o"))


class TestDeterminism(unittest.TestCase):
    def test_same_sequence_same_state(self):
        def run():
            clock = _Clock()
            cb = CircuitBreaker(cooldown_seconds=120.0, clock=clock)
            cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
            cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
            cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
            clock.advance(121)
            return cb.breaker_state("openai", "gpt-4o")
        self.assertEqual(run(), run())  # no randomness/jitter


if __name__ == "__main__":
    unittest.main()
