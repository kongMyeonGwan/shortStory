"""Circuit breaker for provider/model resilience (F4-pre step 2).

Deterministic, no random jitter. Time comes from an injectable monotonic clock so
tests are fully reproducible. The breaker only *decides availability and records
transitions* — it does not retry, isolate, or alert (that is F4).

Approved per-ErrorClass policy:

  TRANSIENT       provider+model key; 3 consecutive fails -> OPEN for cooldown (120s).
  MODEL_NOT_FOUND provider+model key; first detection -> excluded immediately
                  (OPEN with a very long cooldown; the id did not resolve, so there
                  is no point re-trying it until config/the model catalog changes).
  AUTH            provider/credential key; immediate block (OPEN).
  RATE_LIMITED  provider/account key; cooldown (OPEN for cooldown).
  BAD_REQUEST   never opens the breaker (caller error, surface immediately).
  UNKNOWN       never opens the breaker here; F4 decides retry/isolate/alert.

State machine per key: CLOSED -> (threshold/immediate) -> OPEN -> (cooldown) ->
HALF_OPEN -> success -> CLOSED, or HALF_OPEN -> failure -> OPEN again.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Iterator, Protocol, runtime_checkable

from app.services.llm.errors import ErrorClass


class BreakerState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


# Very long cooldown for a model id that did not resolve (MODEL_NOT_FOUND):
# excluded until config / the model catalog changes. Not infinite so a very
# long-lived process can still re-probe.
_MODEL_NOT_FOUND_COOLDOWN_SECONDS = 24 * 3600

# Which classes open the breaker, at what key granularity, and how.
# threshold=1 means "open on first occurrence".
@dataclass(frozen=True)
class _Policy:
    opens: bool
    scope: str            # "provider_model" | "provider"
    threshold: int
    cooldown_seconds: float


def _default_policies(cooldown_seconds: float) -> dict[ErrorClass, _Policy]:
    return {
        ErrorClass.TRANSIENT: _Policy(True, "provider_model", 3, cooldown_seconds),
        ErrorClass.MODEL_NOT_FOUND: _Policy(True, "provider_model", 1, _MODEL_NOT_FOUND_COOLDOWN_SECONDS),
        ErrorClass.AUTH: _Policy(True, "provider", 1, cooldown_seconds),
        ErrorClass.RATE_LIMITED: _Policy(True, "provider", 1, cooldown_seconds),
        ErrorClass.BAD_REQUEST: _Policy(False, "provider_model", 0, 0.0),
        ErrorClass.UNKNOWN: _Policy(False, "provider_model", 0, 0.0),
    }


@dataclass
class _Entry:
    state: BreakerState = BreakerState.CLOSED
    consecutive_failures: int = 0
    opened_at: float | None = None
    cooldown_seconds: float = 0.0
    last_error_class: ErrorClass | None = None
    history: list[dict] = field(default_factory=list)


# ── Storage layer ───────────────────────────────────────────────────────────
# The breaker state lives behind this interface so the current in-process dict
# can later be swapped for a shared store (e.g. Redis) without touching the state
# machine. Only the *design* is opened here; the sole implementation stays
# in-memory (approved: no Redis implementation now).
@runtime_checkable
class BreakerStorage(Protocol):
    """Keyed store of breaker entries. Implementations must be safe to read via
    ``get`` returning None for an unknown key and to lazily create via ``entry``.
    A future Redis backend would serialize ``_Entry`` per key; the state machine
    below never assumes the store is local."""

    def get(self, key: str) -> _Entry | None: ...
    def entry(self, key: str) -> _Entry: ...  # get-or-create
    def keys(self) -> Iterator[str]: ...


class InMemoryBreakerStorage:
    """Default process-local storage. Behaviourally identical to the previous
    inline dict — extracting it changes no breaker semantics."""

    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}

    def get(self, key: str) -> _Entry | None:
        return self._entries.get(key)

    def entry(self, key: str) -> _Entry:
        return self._entries.setdefault(key, _Entry())

    def keys(self) -> Iterator[str]:
        return iter(list(self._entries.keys()))


class CircuitBreaker:
    """Tracks availability per (provider, model) and per provider.

    Two key scopes coexist: an availability check for a (provider, model) consults
    BOTH its provider_model entry and its provider entry — either being OPEN blocks
    the candidate (AUTH/RATE_LIMITED block the whole provider; TRANSIENT/NOT_FOUND
    block just that model).
    """

    def __init__(
        self,
        *,
        cooldown_seconds: float = 120.0,
        clock: Callable[[], float] | None = None,
        policies: dict[ErrorClass, _Policy] | None = None,
        storage: BreakerStorage | None = None,
    ):
        self._clock = clock or time.monotonic
        self._policies = policies or _default_policies(cooldown_seconds)
        self._storage: BreakerStorage = storage or InMemoryBreakerStorage()

    # ── key helpers ─────────────────────────────────────────────
    @staticmethod
    def _provider_key(provider: str) -> str:
        return f"provider::{provider}"

    @staticmethod
    def _provider_model_key(provider: str, model: str) -> str:
        return f"pm::{provider}::{model}"

    def _entry(self, key: str) -> _Entry:
        return self._storage.entry(key)

    def _keys_for(self, provider: str, model: str) -> list[str]:
        return [self._provider_key(provider), self._provider_model_key(provider, model)]

    # ── availability ────────────────────────────────────────────
    def state_of(self, key: str) -> BreakerState:
        entry = self._storage.get(key)
        if entry is None:
            return BreakerState.CLOSED
        self._maybe_half_open(entry)
        return entry.state

    def is_available(self, provider: str, model: str) -> bool:
        """True if neither the provider nor the (provider, model) is OPEN."""
        for key in self._keys_for(provider, model):
            if self.state_of(key) == BreakerState.OPEN:
                return False
        return True

    def breaker_state(self, provider: str, model: str) -> BreakerState:
        """Coarse state for metrics: OPEN if either scope open, else worst of the two."""
        states = [self.state_of(k) for k in self._keys_for(provider, model)]
        if BreakerState.OPEN in states:
            return BreakerState.OPEN
        if BreakerState.HALF_OPEN in states:
            return BreakerState.HALF_OPEN
        return BreakerState.CLOSED

    def _maybe_half_open(self, entry: _Entry) -> None:
        if entry.state != BreakerState.OPEN or entry.opened_at is None:
            return
        if self._clock() - entry.opened_at >= entry.cooldown_seconds:
            entry.state = BreakerState.HALF_OPEN
            entry.history.append({"t": self._clock(), "to": BreakerState.HALF_OPEN.value})

    # ── transitions ─────────────────────────────────────────────
    def record_success(self, provider: str, model: str) -> None:
        """A successful call closes both scopes and resets counters."""
        for key in self._keys_for(provider, model):
            entry = self._storage.get(key)
            if entry is None:
                continue
            if entry.state != BreakerState.CLOSED or entry.consecutive_failures:
                entry.history.append({"t": self._clock(), "to": BreakerState.CLOSED.value})
            entry.state = BreakerState.CLOSED
            entry.consecutive_failures = 0
            entry.opened_at = None

    def record_failure(self, provider: str, model: str, error_class: ErrorClass) -> None:
        """Apply the policy for ``error_class`` to the appropriate scope."""
        policy = self._policies.get(error_class)
        if policy is None or not policy.opens:
            return  # BAD_REQUEST / UNKNOWN: never open here.
        key = (
            self._provider_key(provider)
            if policy.scope == "provider"
            else self._provider_model_key(provider, model)
        )
        entry = self._entry(key)
        entry.last_error_class = error_class

        # In HALF_OPEN, any qualifying failure re-opens immediately.
        if entry.state == BreakerState.HALF_OPEN:
            self._open(entry, policy.cooldown_seconds)
            return

        entry.consecutive_failures += 1
        if entry.consecutive_failures >= policy.threshold:
            self._open(entry, policy.cooldown_seconds)

    def _open(self, entry: _Entry, cooldown_seconds: float) -> None:
        entry.state = BreakerState.OPEN
        entry.opened_at = self._clock()
        entry.cooldown_seconds = cooldown_seconds
        entry.history.append({"t": self._clock(), "to": BreakerState.OPEN.value})
