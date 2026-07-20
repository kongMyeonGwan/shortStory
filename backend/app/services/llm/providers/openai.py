"""OpenAI chat provider — a thin SDK adapter (F4-pre step 3).

Responsibilities (only these):
  * make the raw ``chat.completions.create`` call for a given model, and
  * map any openai SDK exception onto the standard ``ErrorClass``.

No retry, no fallback, no breaker, no metrics — those belong to the
ExecutionPipeline. The AsyncOpenAI client is injectable so tests never touch the
network and no API key is required.
"""
from __future__ import annotations

from typing import Any

from app.services.llm.errors import ErrorClass, classify_openai_error
from app.services.llm.providers.base import ProviderResponse


class OpenAIChatProvider:
    name = "openai"

    def __init__(self, client: Any) -> None:
        # ``client`` is an AsyncOpenAI-like object (real or a test double). Kept
        # explicit so the app owns credential/config and tests inject a fake.
        self._client = client

    async def chat(self, model: str, messages: list[dict[str, Any]], **kwargs: Any) -> ProviderResponse:
        resp = await self._client.chat.completions.create(
            model=model,
            messages=messages,
            **kwargs,
        )
        text = None
        try:
            text = resp.choices[0].message.content
        except (AttributeError, IndexError, KeyError):
            text = None
        http_status = getattr(resp, "status_code", None)
        return ProviderResponse(text=text, http_status=http_status, raw=resp)

    def classify_error(self, exc: BaseException) -> ErrorClass:
        return classify_openai_error(exc)
