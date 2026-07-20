"""Provider-independent AI client — the thin public entry point (F4-pre step 3).

The client owns almost no logic. It:
  * holds the provider registry, the resolver, and the execution pipeline, and
  * exposes ``chat(role, messages, ...)`` which resolves the role to a candidate
    chain and hands everything to the pipeline.

All retry / fallback / breaker / metrics behaviour lives in the ExecutionPipeline
(not here). Call sites depend only on this surface and only ever pass a *role*.
"""
from __future__ import annotations

from typing import Any

from app.services.llm.pipeline import CallContext, ExecutionPipeline
from app.services.llm.providers.base import ProviderResponse
from app.services.llm.resolver import Resolver


class AIClient:
    def __init__(
        self,
        *,
        providers: dict[str, Any],
        resolver: Resolver | None = None,
        pipeline: ExecutionPipeline | None = None,
    ) -> None:
        self._providers = dict(providers)
        self._resolver = resolver or Resolver()
        self._pipeline = pipeline or ExecutionPipeline()

    async def chat(
        self,
        *,
        role: str,
        messages: list[dict[str, Any]],
        job_id: str | None = None,
        request_id: str | None = None,
        **call_kwargs: Any,
    ) -> ProviderResponse:
        """Resolve ``role`` to a candidate chain and execute it via the pipeline.

        Raises ``AllProvidersExhausted`` when every candidate fails or is blocked
        (the terminal F4-pre signal; F4 decides isolation/alerting/batch retry).
        """
        chain = self._resolver.resolve(role)
        context = CallContext(role=role, capability="chat", job_id=job_id, request_id=request_id)
        return await self._pipeline.execute_chat(
            providers=self._providers,
            chain=chain,
            messages=messages,
            context=context,
            **call_kwargs,
        )

    @property
    def resolver(self) -> Resolver:
        return self._resolver

    @property
    def pipeline(self) -> ExecutionPipeline:
        return self._pipeline


def build_default_chat_client(openai_client: Any) -> "AIClient":
    """Assemble the default chat client from an AsyncOpenAI-like client.

    Kept out of module import time so nothing constructs an SDK client (or reads a
    key) merely by importing the package. Call sites build this once and reuse it.
    """
    from app.services.llm.providers.openai import OpenAIChatProvider

    return AIClient(providers={"openai": OpenAIChatProvider(openai_client)})
