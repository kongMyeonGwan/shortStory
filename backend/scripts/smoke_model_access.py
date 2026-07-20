"""Smoke-test which models the current account can actually reach (F4-pre).

Per the approved decision: do NOT guess accessible model ids. Run this against the
live account to confirm each candidate before putting it in a role's fallback
chain. Read-only, cheap probes. Never commit results — model access changes over time.

Usage (from backend/, with OPENAI_API_KEY / ELEVENLABS_API_KEY in env or .env):
    python scripts/smoke_model_access.py

It prints, per candidate: OK / MODEL_NOT_FOUND / AUTH / RATE_LIMITED / TRANSIENT.
Nothing here is imported by the app or the test suite.
"""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm.errors import classify_openai_error, classify_elevenlabs_error  # noqa: E402

# Candidates to verify. These are probes only — the real chain lives in env config.
CHAT_CANDIDATES = ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "gpt-4o-2024-11-20"]
IMAGE_CANDIDATES = ["gpt-image-1-mini", "gpt-image-1", "dall-e-3"]
TTS_CANDIDATES = ["eleven_flash_v2_5", "eleven_turbo_v2_5", "eleven_multilingual_v2"]


async def probe_chat(model: str) -> str:
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY", ""))
    try:
        await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
            temperature=0.0,
        )
        return "OK"
    except Exception as exc:  # noqa: BLE001
        return classify_openai_error(exc).value


async def probe_image(model: str) -> str:
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY", ""))
    try:
        # Smallest allowed request; we only care whether the model id is reachable.
        await client.images.generate(model=model, prompt="a gray dot", n=1, size="1024x1024")
        return "OK"
    except Exception as exc:  # noqa: BLE001
        return classify_openai_error(exc).value


def probe_tts(model: str) -> str:
    from elevenlabs.client import ElevenLabs
    client = ElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY", ""))
    try:
        stream = client.text_to_speech.convert(
            voice_id="pNInz6obpgDQGcFmaJgB",
            model_id=model,
            text="hi",
        )
        # Pull one chunk to force the request.
        for _ in stream:
            break
        return "OK"
    except Exception as exc:  # noqa: BLE001
        return classify_elevenlabs_error(exc).value


async def main() -> None:
    have_openai = bool(os.getenv("OPENAI_API_KEY"))
    have_eleven = bool(os.getenv("ELEVENLABS_API_KEY"))
    print(f"OPENAI_API_KEY present: {have_openai} | ELEVENLABS_API_KEY present: {have_eleven}\n")

    if have_openai:
        print("== chat candidates ==")
        for m in CHAT_CANDIDATES:
            print(f"  {m:24s} -> {await probe_chat(m)}")
        print("== image candidates ==")
        for m in IMAGE_CANDIDATES:
            print(f"  {m:24s} -> {await probe_image(m)}")
    else:
        print("(skipping OpenAI probes - no key)")

    if have_eleven:
        print("== tts candidates ==")
        for m in TTS_CANDIDATES:
            print(f"  {m:24s} -> {probe_tts(m)}")
    else:
        print("(skipping ElevenLabs probes - no key)")


if __name__ == "__main__":
    asyncio.run(main())
