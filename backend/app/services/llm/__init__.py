"""Provider-independent AI model client (F4-pre: model resilience).

Public surface is assembled incrementally per the F4-pre plan
(docs/F4pre_model_resilience_plan.md).
  Step 1: error classification.
  Step 2: circuit breaker + metrics.
  Step 3: resolver + providers + execution pipeline + thin AIClient.
"""
from __future__ import annotations

from app.services.llm.errors import (
    ErrorClass,
    ProviderCallError,
    AllProvidersExhausted,
    classify_openai_error,
    classify_elevenlabs_error,
    classify_status_code,
)
from app.services.llm.breaker import (
    CircuitBreaker,
    BreakerState,
    BreakerStorage,
    InMemoryBreakerStorage,
)
from app.services.llm.metrics import (
    CallMetric,
    REQUIRED_FIELDS,
    EMITTED_FIELDS,
    EVENT_VERSION,
    record,
    get_job_metrics,
    summarize_job_metrics,
    clear_job_metrics,
)
from app.services.llm.resolver import Candidate, Resolver
from app.services.llm.pipeline import CallContext, ExecutionPipeline
from app.services.llm.mock_policy import (
    MockDecision,
    evaluate_mock_eligibility,
    ELIGIBLE_CLASSES,
    HARD_BLOCK_CLASSES,
)
from app.services.llm.providers.base import ChatProvider, ProviderResponse
from app.services.llm.providers.openai import OpenAIChatProvider
from app.services.llm.client import AIClient, build_default_chat_client

__all__ = [
    # errors
    "ErrorClass",
    "ProviderCallError",
    "AllProvidersExhausted",
    "classify_openai_error",
    "classify_elevenlabs_error",
    "classify_status_code",
    # breaker
    "CircuitBreaker",
    "BreakerState",
    "BreakerStorage",
    "InMemoryBreakerStorage",
    # metrics
    "CallMetric",
    "REQUIRED_FIELDS",
    "EMITTED_FIELDS",
    "EVENT_VERSION",
    "record",
    "get_job_metrics",
    "summarize_job_metrics",
    "clear_job_metrics",
    # resolver / pipeline / providers / client
    "Candidate",
    "Resolver",
    "CallContext",
    "ExecutionPipeline",
    "MockDecision",
    "evaluate_mock_eligibility",
    "ELIGIBLE_CLASSES",
    "HARD_BLOCK_CLASSES",
    "ChatProvider",
    "ProviderResponse",
    "OpenAIChatProvider",
    "AIClient",
    "build_default_chat_client",
]
