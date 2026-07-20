"""Final-safety-net (mock) eligibility policy (F4-pre).

When every provider candidate for a role is exhausted, the caller must decide
whether to emit a local *mock* result (a degraded but publishable safety net) or
to surface ``AllProvidersExhausted`` for F4 (operator alerting / isolation).

This decision is NOT ``terminal_error_class`` alone — a single terminal class hides
what happened earlier in the chain (e.g. an AUTH on one provider followed by a
TRANSIENT on another). Instead we analyse the WHOLE attempt history with a mixed
policy that respects each error class's *scope*:

  * BAD_REQUEST  — request-global. If it appears ANYWHERE, the request itself is
                   malformed; retrying/mocking is pointless -> BLOCK.
  * UNKNOWN      — unclassifiable. F4-pre makes no policy decision -> BLOCK (F4).
  * AUTH         — provider/credential-scoped. It only disqualifies ITS provider,
                   not the whole request. A mock is still allowed if SOME OTHER
                   provider was exhausted with a mock-eligible class. If AUTH is
                   the only kind of failure (no eligible failure on any other
                   provider), there is no viable path -> BLOCK.
  * MODEL_NOT_FOUND / RATE_LIMITED / TRANSIENT — mock-eligible failures.

Allow iff: no BAD_REQUEST and no UNKNOWN anywhere, AND at least one mock-eligible
failure exists. AUTH-only (with no eligible failure) is blocked.

Pure and deterministic: same attempts list -> same MockDecision, no side effects,
no clock, no randomness.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.services.llm.errors import ErrorClass

# Error classes for which a mock safety net is acceptable.
ELIGIBLE_CLASSES: frozenset[str] = frozenset({
    ErrorClass.MODEL_NOT_FOUND.value,
    ErrorClass.RATE_LIMITED.value,
    ErrorClass.TRANSIENT.value,
})
# Error classes that block a mock outright if they appear anywhere in the history.
HARD_BLOCK_CLASSES: frozenset[str] = frozenset({
    ErrorClass.BAD_REQUEST.value,
    ErrorClass.UNKNOWN.value,
})


@dataclass(frozen=True)
class MockDecision:
    allowed: bool
    reason: str
    # Hard-blocking classes (BAD_REQUEST/UNKNOWN) actually seen in the history.
    blocking_error_classes: list[str] = field(default_factory=list)
    # provider names that failed specifically with AUTH.
    provider_auth_failures: list[str] = field(default_factory=list)
    # Distinct mock-eligible failure classes seen (MODEL_NOT_FOUND/RATE_LIMITED/TRANSIENT).
    eligible_failure_classes: list[str] = field(default_factory=list)


def evaluate_mock_eligibility(attempts: list[dict]) -> MockDecision:
    """Decide mock eligibility from the full attempt history.

    ``attempts`` is the list carried by ``AllProvidersExhausted`` — each item is a
    dict with at least ``provider``, ``model``, ``error_class`` and ``outcome``.
    Items with no ``error_class`` (e.g. breaker-``blocked`` skips) carry no failure
    signal and are ignored by the policy.
    """
    blocking: list[str] = []
    auth_providers: list[str] = []
    eligible: list[str] = []

    for a in attempts:
        ec = a.get("error_class")
        if ec is None:
            continue  # 'blocked' skip or non-failure: no signal to weigh.
        if ec in HARD_BLOCK_CLASSES:
            if ec not in blocking:
                blocking.append(ec)
        elif ec == ErrorClass.AUTH.value:
            provider = str(a.get("provider"))
            if provider not in auth_providers:
                auth_providers.append(provider)
        elif ec in ELIGIBLE_CLASSES:
            if ec not in eligible:
                eligible.append(ec)
        # Any other/unexpected value is treated conservatively as no eligible
        # signal (it simply doesn't enable a mock).

    # Order-independent, human-readable outputs.
    blocking.sort()
    auth_providers.sort()
    eligible.sort()

    if blocking:
        return MockDecision(
            allowed=False,
            reason=f"hard-block error class(es) present: {', '.join(blocking)}",
            blocking_error_classes=blocking,
            provider_auth_failures=auth_providers,
            eligible_failure_classes=eligible,
        )
    if not eligible:
        # Only AUTH (or nothing) — no viable mock-eligible path.
        reason = (
            "AUTH-only failures with no mock-eligible failure on any other provider"
            if auth_providers else
            "no mock-eligible failure in attempt history"
        )
        return MockDecision(
            allowed=False,
            reason=reason,
            blocking_error_classes=blocking,
            provider_auth_failures=auth_providers,
            eligible_failure_classes=eligible,
        )
    # Eligible failure exists and nothing hard-blocks. AUTH on some providers is
    # tolerated because another provider was exhausted with a mock-eligible class.
    reason = f"mock-eligible failure(s) present: {', '.join(eligible)}"
    if auth_providers:
        reason += f"; AUTH on provider(s) {', '.join(auth_providers)} tolerated (other providers eligible)"
    return MockDecision(
        allowed=True,
        reason=reason,
        blocking_error_classes=blocking,
        provider_auth_failures=auth_providers,
        eligible_failure_classes=eligible,
    )
