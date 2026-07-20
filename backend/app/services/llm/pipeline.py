"""Execution pipeline — owns retry / fallback / breaker / metrics (F4-pre step 3).

The AIClient is intentionally thin; ALL cross-candidate control flow lives here:

  for each candidate in the resolved chain:
      if breaker says the candidate is unavailable -> record a 'blocked' metric,
          skip to the next candidate (this IS the fallback move);
      else call the provider:
          success -> record success, tell the breaker, return the response;
          failure -> classify via the provider, record the failure with the
              breaker, emit a 'fallback'/'exhausted' metric, continue.
  chain exhausted -> raise AllProvidersExhausted(role, attempts).

Determinism: candidate order comes from the resolver; the breaker uses an
injectable monotonic clock; there is no random jitter here. A metrics failure is
best-effort and never breaks the call.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from app.services.llm.breaker import CircuitBreaker
from app.services.llm.errors import AllProvidersExhausted, ErrorClass
from app.services.llm.metrics import CallMetric, record as record_metric
from app.services.llm.providers.base import ProviderResponse
from app.services.llm.resolver import Candidate


@dataclass(frozen=True)
class CallContext:
    """Per-call identifiers for metrics/observability. Never carries prompt/PII."""
    role: str
    capability: str = "chat"
    job_id: str | None = None
    request_id: str | None = None


def _http_status_of(exc: BaseException) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(exc, "status", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


class ExecutionPipeline:
    """Walks a candidate chain applying breaker + metrics, returning the first
    successful ProviderResponse or raising AllProvidersExhausted."""

    def __init__(
        self,
        *,
        breaker: CircuitBreaker | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._breaker = breaker or CircuitBreaker()
        # Wall clock only for latency measurement in metrics (not for breaker
        # timing, which uses the breaker's own injected monotonic clock).
        self._clock = clock or time.monotonic

    @property
    def breaker(self) -> CircuitBreaker:
        return self._breaker

    async def execute_chat(
        self,
        *,
        providers: dict[str, Any],
        chain: list[Candidate],
        messages: list[dict[str, Any]],
        context: CallContext,
        **call_kwargs: Any,
    ) -> ProviderResponse:
        request_id = context.request_id or uuid.uuid4().hex
        attempts: list[dict[str, Any]] = []
        fallback_count = 0

        for index, cand in enumerate(chain):
            provider = providers.get(cand.provider)
            breaker_state = self._breaker.breaker_state(cand.provider, cand.model).value

            # A missing provider registration or an OPEN breaker both mean "skip
            # this candidate" — recorded as a blocked attempt, then fall back.
            if provider is None or not self._breaker.is_available(cand.provider, cand.model):
                self._emit(
                    context, request_id, cand, attempt=index + 1, candidate_index=index,
                    fallback_count=fallback_count, latency_ms=None, http_status=None,
                    exception_type=None,
                    error_class=(None if provider is not None else ErrorClass.UNKNOWN.value),
                    breaker_state=breaker_state, outcome="blocked",
                )
                attempts.append({"provider": cand.provider, "model": cand.model,
                                 "error_class": None, "outcome": "blocked"})
                fallback_count += 1
                continue

            start = self._clock()
            try:
                resp = await provider.chat(cand.model, messages, **call_kwargs)
            except Exception as exc:  # noqa: BLE001 - classified below
                latency_ms = (self._clock() - start) * 1000.0
                error_class = provider.classify_error(exc)
                self._breaker.record_failure(cand.provider, cand.model, error_class)
                is_last = index == len(chain) - 1
                self._emit(
                    context, request_id, cand, attempt=index + 1, candidate_index=index,
                    fallback_count=fallback_count, latency_ms=latency_ms,
                    http_status=_http_status_of(exc), exception_type=type(exc).__name__,
                    error_class=error_class.value,
                    breaker_state=self._breaker.breaker_state(cand.provider, cand.model).value,
                    outcome="exhausted" if is_last else "fallback",
                )
                attempts.append({"provider": cand.provider, "model": cand.model,
                                 "error_class": error_class.value, "outcome": "failed"})
                fallback_count += 1
                continue

            # Success.
            latency_ms = (self._clock() - start) * 1000.0
            self._breaker.record_success(cand.provider, cand.model)
            self._emit(
                context, request_id, cand, attempt=index + 1, candidate_index=index,
                fallback_count=fallback_count, latency_ms=latency_ms,
                http_status=resp.http_status, exception_type=None, error_class=None,
                breaker_state=self._breaker.breaker_state(cand.provider, cand.model).value,
                outcome="success",
            )
            return resp

        raise AllProvidersExhausted(context.role, attempts)

    def _emit(
        self, context: CallContext, request_id: str, cand: Candidate, *,
        attempt: int, candidate_index: int, fallback_count: int,
        latency_ms: float | None, http_status: int | None,
        exception_type: str | None, error_class: str | None,
        breaker_state: str, outcome: str,
    ) -> None:
        record_metric(CallMetric(
            job_id=context.job_id, request_id=request_id, role=context.role,
            capability=context.capability, provider=cand.provider, model=cand.model,
            attempt=attempt, candidate_index=candidate_index,
            fallback_count=fallback_count, latency_ms=latency_ms,
            http_status=http_status, exception_type=exception_type,
            error_class=error_class, breaker_state=breaker_state, outcome=outcome,
        ))
