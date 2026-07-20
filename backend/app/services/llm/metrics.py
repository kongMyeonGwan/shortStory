"""Per-call metrics for the AI client (F4-pre step 2).

One record per provider attempt. Recorded to BOTH a structured JSON log line and
an in-memory job-report sink so a job can carry its own call metrics (same
philosophy as F3's unknown_input observability).

Hard rules (approved):
  * Required fields: job_id, request_id, role, capability, provider, model,
    attempt, candidate_index, fallback_count, latency_ms, http_status,
    exception_type, error_class, breaker_state, outcome.
  * Every emitted record also carries an ``event_version`` envelope field so a
    future schema change stays log-compatible (readers can branch on version).
  * NEVER record prompt bodies, API keys, or PII.
  * Recording must never break the underlying request (best-effort; swallow all
    errors in the sink).
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from typing import Any

logger = logging.getLogger("app.services.llm.metrics")

# Bump when the emitted metric schema changes (fields added/removed/renamed) so
# downstream log consumers can stay backward-compatible across versions.
EVENT_VERSION = 1

# The exact required field set, used to validate records in tests and to guard
# against accidentally logging extra (possibly sensitive) keys.
REQUIRED_FIELDS: tuple[str, ...] = (
    "job_id", "request_id", "role", "capability", "provider", "model",
    "attempt", "candidate_index", "fallback_count", "latency_ms",
    "http_status", "exception_type", "error_class", "breaker_state", "outcome",
)

# The full whitelist that may appear in an emitted record: the required payload
# fields plus the version envelope. Nothing outside this set is ever emitted.
EMITTED_FIELDS: tuple[str, ...] = ("event_version",) + REQUIRED_FIELDS


@dataclass(frozen=True)
class CallMetric:
    job_id: str | None
    request_id: str | None
    role: str | None
    capability: str | None
    provider: str | None
    model: str | None
    attempt: int
    candidate_index: int
    fallback_count: int
    latency_ms: float | None
    http_status: int | None
    exception_type: str | None
    error_class: str | None
    breaker_state: str | None
    outcome: str  # "success" | "fallback" | "exhausted" | "blocked"
    event_version: int = EVENT_VERSION  # schema-envelope; keep last (defaulted)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# In-memory sink keyed by job_id so a running job can attach its own metrics to the
# job report. Bounded implicitly by job lifetime; F4 owns any longer retention.
_JOB_METRICS: dict[str, list[dict[str, Any]]] = {}


def record(metric: CallMetric) -> None:
    """Record a metric to the JSON log and the per-job sink. Best-effort.

    Any failure here is swallowed and logged at debug — a metrics problem must not
    fail the AI call it describes.
    """
    try:
        payload = metric.to_dict()
        # Defensive: only the whitelisted fields are ever emitted, so a future
        # caller cannot accidentally leak a prompt/secret through this path.
        safe = {k: payload.get(k) for k in EMITTED_FIELDS}
        logger.info("llm_call_metric %s", json.dumps(safe, ensure_ascii=False, sort_keys=True))
        if metric.job_id:
            _JOB_METRICS.setdefault(metric.job_id, []).append(safe)
    except Exception:  # pragma: no cover - defensive; must never raise
        logger.debug("llm metric recording failed (ignored)", exc_info=True)


def get_job_metrics(job_id: str) -> list[dict[str, Any]]:
    """Return the metric records collected for a job (for the job report)."""
    return list(_JOB_METRICS.get(job_id, []))


def summarize_job_metrics(job_id: str) -> dict[str, Any]:
    """Compact aggregate for the job report: counts by outcome / error_class / provider."""
    records = _JOB_METRICS.get(job_id, [])
    by_outcome: dict[str, int] = {}
    by_error_class: dict[str, int] = {}
    by_provider: dict[str, int] = {}
    total_fallbacks = 0
    for r in records:
        by_outcome[str(r.get("outcome"))] = by_outcome.get(str(r.get("outcome")), 0) + 1
        ec = r.get("error_class")
        if ec:
            by_error_class[str(ec)] = by_error_class.get(str(ec), 0) + 1
        prov = r.get("provider")
        if prov:
            by_provider[str(prov)] = by_provider.get(str(prov), 0) + 1
        total_fallbacks += int(r.get("fallback_count") or 0)
    return {
        "total_calls": len(records),
        "by_outcome": {k: by_outcome[k] for k in sorted(by_outcome)},
        "by_error_class": {k: by_error_class[k] for k in sorted(by_error_class)},
        "by_provider": {k: by_provider[k] for k in sorted(by_provider)},
        "total_fallback_count": total_fallbacks,
    }


def clear_job_metrics(job_id: str) -> None:
    """Drop a job's metrics (call after the job report is written)."""
    _JOB_METRICS.pop(job_id, None)
