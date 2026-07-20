import unittest

from app.services.llm.breaker import (
    BreakerState,
    BreakerStorage,
    CircuitBreaker,
    InMemoryBreakerStorage,
    _Entry,
)
from app.services.llm.errors import ErrorClass


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class _RecordingStorage:
    """Custom storage proving the breaker only touches state through the
    interface — a future Redis backend can slot in the same way."""
    def __init__(self):
        self._entries = {}
        self.gets = 0
        self.creates = 0

    def get(self, key):
        self.gets += 1
        return self._entries.get(key)

    def entry(self, key):
        if key not in self._entries:
            self.creates += 1
            self._entries[key] = _Entry()
        return self._entries[key]

    def keys(self):
        return iter(list(self._entries.keys()))


class TestStorageInterface(unittest.TestCase):
    def test_in_memory_satisfies_protocol(self):
        self.assertIsInstance(InMemoryBreakerStorage(), BreakerStorage)

    def test_recording_storage_satisfies_protocol(self):
        self.assertIsInstance(_RecordingStorage(), BreakerStorage)

    def test_default_storage_is_in_memory(self):
        cb = CircuitBreaker(clock=_Clock())
        self.assertIsInstance(cb._storage, InMemoryBreakerStorage)


class TestInjectedStorageBehaviourUnchanged(unittest.TestCase):
    def test_open_and_recover_through_custom_storage(self):
        clock = _Clock()
        store = _RecordingStorage()
        cb = CircuitBreaker(cooldown_seconds=120.0, clock=clock, storage=store)

        for _ in range(3):
            cb.record_failure("openai", "gpt-4o", ErrorClass.TRANSIENT)
        self.assertFalse(cb.is_available("openai", "gpt-4o"))
        self.assertGreater(store.creates, 0)  # went through the injected store

        clock.advance(121)
        self.assertTrue(cb.is_available("openai", "gpt-4o"))
        self.assertEqual(cb.breaker_state("openai", "gpt-4o"), BreakerState.HALF_OPEN)
        cb.record_success("openai", "gpt-4o")
        self.assertEqual(cb.breaker_state("openai", "gpt-4o"), BreakerState.CLOSED)

    def test_not_found_excludes_only_that_model(self):
        cb = CircuitBreaker(clock=_Clock(), storage=_RecordingStorage())
        cb.record_failure("openai", "gpt-4o", ErrorClass.MODEL_NOT_FOUND)
        self.assertFalse(cb.is_available("openai", "gpt-4o"))
        self.assertTrue(cb.is_available("openai", "gpt-4.1"))


if __name__ == "__main__":
    unittest.main()
