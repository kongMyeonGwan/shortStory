"""Provider protocol + response type shared by all providers (F4-pre step 3)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from app.services.llm.errors import ErrorClass


@dataclass(frozen=True)
class ProviderResponse:
    """Normalized result of one provider call.

    ``text`` is the primary chat/vision output (None for non-text capabilities).
    ``http_status`` is captured for metrics when the SDK exposes it. ``raw`` keeps
    the underlying SDK object for callers that still need vendor-specific fields
    during the incremental migration; it is never logged.
    """
    text: str | None = None
    http_status: int | None = None
    raw: Any = None


@runtime_checkable
class ChatProvider(Protocol):
    """Capability-specific interface: chat only. Image/TTS providers are separate
    protocols (added when those capabilities migrate) so a provider never bundles
    unrelated capabilities."""

    name: str

    async def chat(self, model: str, messages: list[dict[str, Any]], **kwargs: Any) -> ProviderResponse: ...

    def classify_error(self, exc: BaseException) -> ErrorClass: ...
