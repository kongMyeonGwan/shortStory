"""Provider-independent error classification (F4-pre step 1).

Every provider SDK raises its own exception types. This module maps them onto a
single, provider-agnostic ``ErrorClass`` enum so the resolver, circuit breaker and
metrics never branch on a specific SDK's strings or classes. Classification is
purely type/status based — no message string matching (the brittle pattern this
work replaces).

The six standard classes and how downstream reacts (per approved policy):

* MODEL_NOT_FOUND — the model id could not be resolved (OpenAI ``NotFoundError`` /
                    HTTP 404). Exclude that (provider, model) immediately and try
                    the next candidate. Same handling as any other unusable model.
* RATE_LIMITED    — 429. Cooldown the provider/account.
* AUTH            — 401/403. Block provider/credential immediately.
* TRANSIENT       — 5xx / network / timeout. provider+model breaker: 3 fails -> OPEN.
* BAD_REQUEST     — 4xx we caused (400/422). Do NOT open breaker; surface immediately.
* UNKNOWN         — anything unclassified. F4-pre does NOT guess a retry policy for
                    UNKNOWN — it records it and leaves retry/isolate/alert to F4.

Design note (revised after live measurement, 2026-07-11): the OpenAI API does NOT
tell us *why* a model id fails to resolve. Empirically, a retired model, a model
this account cannot access, and a plain typo ALL return the same signal:
``NotFoundError`` / status 404 / ``error.code == None`` / ``error.type == None``
(8/8 probes identical). The API only reports "not found", never "retired".

Therefore we classify by the fact the API actually gives us — ``MODEL_NOT_FOUND`` —
and deliberately do NOT assert "retired". A ``NotFoundError`` (or a 404) is
``MODEL_NOT_FOUND`` on its own; the older structured-body check is kept only as a
forward-compatible signal in case a provider ever populates it.
"""
from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorClass(str, Enum):
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH = "AUTH"
    TRANSIENT = "TRANSIENT"
    BAD_REQUEST = "BAD_REQUEST"
    UNKNOWN = "UNKNOWN"


class ProviderCallError(Exception):
    """A single provider+model attempt failed, wrapping the classified cause.

    Carries the provider-agnostic ``error_class`` plus the raw context (status,
    original exception type name) needed for metrics — never the prompt body,
    API key, or any PII.
    """

    def __init__(
        self,
        error_class: ErrorClass,
        *,
        provider: str,
        model: str,
        http_status: int | None = None,
        exception_type: str | None = None,
        message: str | None = None,
    ):
        self.error_class = error_class
        self.provider = provider
        self.model = model
        self.http_status = http_status
        self.exception_type = exception_type
        super().__init__(message or f"{provider}:{model} failed as {error_class.value}")


class AllProvidersExhausted(Exception):
    """Every (provider, model) candidate for a role failed or was blocked.

    This is the terminal F4-pre signal. F4 (isolation queue / alerting / batch
    retry) consumes it; F4-pre only raises it.
    """

    def __init__(self, role: str, attempts: list[dict[str, Any]]):
        self.role = role
        self.attempts = attempts
        last = attempts[-1] if attempts else {}
        super().__init__(
            f"All providers exhausted for role '{role}' after {len(attempts)} attempt(s); "
            f"last error_class={last.get('error_class')}"
        )

    @property
    def terminal_error_class(self) -> str | None:
        """The error_class of the last attempt that actually failed (not 'blocked').

        This is what a caller keys its final-safety-net policy on: e.g. only
        produce a mock when the terminal cause is MODEL_NOT_FOUND / RATE_LIMITED /
        TRANSIENT, never for AUTH / BAD_REQUEST / UNKNOWN. Falls back to the very
        last attempt's error_class if every attempt was blocked.
        """
        for a in reversed(self.attempts):
            ec = a.get("error_class")
            if ec is not None:
                return ec
        return self.attempts[-1].get("error_class") if self.attempts else None

    @property
    def provider_chain(self) -> list[str]:
        """Ordered ``provider:model`` candidates that were attempted."""
        return [f"{a.get('provider')}:{a.get('model')}" for a in self.attempts]

    @property
    def exhausted_providers(self) -> list[str]:
        """``provider:model`` candidates that failed or were blocked."""
        return [
            f"{a.get('provider')}:{a.get('model')}"
            for a in self.attempts
            if a.get("outcome") in ("failed", "blocked", "exhausted", "fallback")
        ]


# ── HTTP-status → ErrorClass (shared base rule) ─────────────────────────────
def classify_status_code(status: int | None, *, body: Any = None) -> ErrorClass:
    """Classify by HTTP status, using a structured error body when present.

    A 404 means the model id did not resolve -> MODEL_NOT_FOUND. This is the fact
    the API reports; we do not upgrade it to a "retired" assertion because the API
    never tells us *why* it was not found (measured: retired / no-access / typo all
    return 404 with an empty error body). The structured-body check is retained only
    as a forward-compatible signal should a provider ever populate code/type.
    """
    if status is None:
        return ErrorClass.UNKNOWN
    # A model-not-found body wins regardless of the exact 4xx status.
    if _body_signals_model_not_found(body):
        return ErrorClass.MODEL_NOT_FOUND
    if status == 429:
        return ErrorClass.RATE_LIMITED
    if status in (401, 403):
        return ErrorClass.AUTH
    if status == 404:
        return ErrorClass.MODEL_NOT_FOUND
    if status in (400, 422):
        return ErrorClass.BAD_REQUEST
    if 500 <= status < 600:
        return ErrorClass.TRANSIENT
    if 400 <= status < 500:
        return ErrorClass.BAD_REQUEST
    return ErrorClass.UNKNOWN


def _body_signals_model_not_found(body: Any) -> bool:
    """Best-effort check for a model-not-found signal in a structured error body.

    Retained for forward compatibility only: measured OpenAI 404s carry an empty
    error body (code/type == None), so this currently never fires. Only inspects
    known error-code/type fields; never logs or returns the body.
    """
    try:
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            code = str(err.get("code") or "").lower()
            etype = str(err.get("type") or "").lower()
            return "model_not_found" in code or "model_not_found" in etype
    except Exception:
        return False
    return False


# ── OpenAI SDK exceptions → ErrorClass ──────────────────────────────────────
def classify_openai_error(exc: BaseException) -> ErrorClass:
    """Map an openai SDK exception to a standard ErrorClass by type, then status.

    Type-first (robust to SDK message changes); falls back to status code, then
    to timeout/connection detection.
    """
    try:
        from openai import (
            APIConnectionError,
            APITimeoutError,
            AuthenticationError,
            BadRequestError,
            NotFoundError,
            PermissionDeniedError,
            RateLimitError,
        )
    except Exception:  # pragma: no cover - openai always present in this app
        return _classify_by_status_attr(exc)

    if isinstance(exc, RateLimitError):
        return ErrorClass.RATE_LIMITED
    if isinstance(exc, (AuthenticationError, PermissionDeniedError)):
        return ErrorClass.AUTH
    if isinstance(exc, (APITimeoutError, APIConnectionError)):
        return ErrorClass.TRANSIENT
    if isinstance(exc, NotFoundError):
        # A NotFoundError means the model id did not resolve. Measured: retired /
        # no-access / typo all surface identically (404, empty error body), so we
        # classify by the fact reported — MODEL_NOT_FOUND — without asserting why.
        return ErrorClass.MODEL_NOT_FOUND
    if isinstance(exc, BadRequestError):
        # A 400 whose body explicitly signals an unknown model is a not-found model.
        if _body_signals_model_not_found(getattr(exc, "body", None)):
            return ErrorClass.MODEL_NOT_FOUND
        return ErrorClass.BAD_REQUEST
    return _classify_by_status_attr(exc)


# ── ElevenLabs SDK exceptions → ErrorClass ──────────────────────────────────
def classify_elevenlabs_error(exc: BaseException) -> ErrorClass:
    """Map an elevenlabs SDK exception (ApiError with .status_code) to ErrorClass."""
    return _classify_by_status_attr(exc)


def _classify_by_status_attr(exc: BaseException) -> ErrorClass:
    """Fallback: read a ``status_code``/``status`` attribute, else detect timeout."""
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(exc, "status", None)
    body = getattr(exc, "body", None)
    if status is not None:
        try:
            return classify_status_code(int(status), body=body)
        except (TypeError, ValueError):
            pass
    name = type(exc).__name__.lower()
    if "timeout" in name or "connection" in name:
        return ErrorClass.TRANSIENT
    return ErrorClass.UNKNOWN
