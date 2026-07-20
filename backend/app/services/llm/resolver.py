"""Role -> (provider, model) candidate chain resolution (F4-pre step 3).

A *role* (``thinking``, ``formatting``, ``structure``, ``image``, ``tts``) is
what call sites ask for; they never name a provider or model. The resolver turns
a role into an ordered, deterministic list of ``Candidate(provider, model)`` —
front is preferred, the rest are fallbacks tried in order.

Design rules (approved):
  * Deterministic: identical config -> identical order. No randomness/shuffling.
  * Model ids are NEVER hardcoded here. They come from config, which is env-driven,
    with defaults that mirror the current single-model settings for backward
    compatibility (so migrating a call site changes no behaviour until a model
    actually fails).
  * The resolver only *orders candidates*. It does not call providers, retry, or
    consult the breaker — that is the ExecutionPipeline's job.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    provider: str
    model: str


# Default role chains. The FIRST entry of each chain mirrors the existing single
# ``settings.*_model`` value so behaviour is unchanged until that model fails and
# the fallback kicks in. These defaults are overridable per role via env (below);
# they are the only place model ids appear, and they exist so the app boots with
# a sane, backward-compatible chain rather than an empty one.
_DEFAULT_CHAINS: dict[str, list[Candidate]] = {
    "thinking": [Candidate("openai", "gpt-4o"), Candidate("openai", "gpt-4.1")],
    "formatting": [Candidate("openai", "gpt-4o-mini"), Candidate("openai", "gpt-4.1-mini")],
    "structure": [Candidate("openai", "gpt-4o-mini"), Candidate("openai", "gpt-4.1-mini")],
    # Continuity judge: reads flagged scene pairs and decides whether a heuristic
    # continuity flag is a real story contradiction. Cheap model is enough — it is
    # a yes/no-with-reason classification, not generation.
    "continuity": [Candidate("openai", "gpt-4o-mini"), Candidate("openai", "gpt-4.1-mini")],
    "image": [Candidate("openai", "gpt-image-1-mini"), Candidate("openai", "gpt-image-1")],
    "tts": [Candidate("elevenlabs", "eleven_flash_v2_5")],
}


def _env_key(role: str) -> str:
    return f"LLM_ROLE_{role.upper()}"


def _parse_chain(raw: str) -> list[Candidate]:
    """Parse an env override into a candidate chain.

    Two accepted forms (both deterministic, order preserved):
      * JSON:  ``[{"provider": "openai", "model": "gpt-4o"}, ...]``
      * CSV :  ``openai:gpt-4o,openai:gpt-4.1``  (provider:model, comma-separated)
    An unparseable/empty override yields an empty chain (caller keeps defaults).
    """
    raw = raw.strip()
    if not raw:
        return []
    if raw.startswith("["):
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            return []
        chain: list[Candidate] = []
        for it in items:
            if isinstance(it, dict) and it.get("provider") and it.get("model"):
                chain.append(Candidate(str(it["provider"]), str(it["model"])))
        return chain
    chain = []
    for part in raw.split(","):
        part = part.strip()
        if not part or ":" not in part:
            continue
        provider, _, model = part.partition(":")
        provider, model = provider.strip(), model.strip()
        if provider and model:
            chain.append(Candidate(provider, model))
    return chain


class Resolver:
    """Resolves a role to an ordered candidate chain.

    Chains are read once at construction: defaults, overlaid by any
    ``LLM_ROLE_<ROLE>`` env override. ``env`` is injectable for deterministic
    tests (no reliance on process env).
    """

    def __init__(self, *, chains: dict[str, list[Candidate]] | None = None,
                 env: dict[str, str] | None = None) -> None:
        source_env = os.environ if env is None else env
        base = {r: list(c) for r, c in (chains or _DEFAULT_CHAINS).items()}
        for role in list(base.keys()):
            override = _parse_chain(source_env.get(_env_key(role), ""))
            if override:
                base[role] = override
        self._chains = base

    def resolve(self, role: str) -> list[Candidate]:
        """Return the ordered candidate chain for ``role`` (a copy).

        Unknown roles resolve to an empty list rather than raising — the pipeline
        turns an empty chain into a clean AllProvidersExhausted with no attempts.
        """
        return list(self._chains.get(role, []))

    def roles(self) -> list[str]:
        return sorted(self._chains.keys())
