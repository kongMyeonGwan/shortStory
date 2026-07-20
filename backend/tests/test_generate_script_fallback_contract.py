"""generate_script fallback — behaviour that survived the F4-pre migration.

The authoritative, current contract lives in
``tests/test_generate_script_resilience_contract.py`` (ErrorClass-driven). This
file retains only the assertions that DID NOT change across the migration:

  * a normal first-call success returns a parsed script (no mock);
  * a non-API error is retried per max_retries;
  * an opaque/UNKNOWN or bad-request error does NOT silently produce a mock;
  * a persistent parse failure raises after retries.

The three legacy string-matching tests that the migration intentionally reversed
(RATE_LIMITED/AUTH firing a mock via message keywords, and the keyword-condition
matrix) were removed — see WORK_HISTORY.md for that history. They are NOT kept as
xfail, to avoid a permanently accumulating xfail set.
"""
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.config import settings
from app.services import script_generator
from app.services.script_generator import generate_script


# A minimal valid script payload the parser/validators accept, mirroring the
# existing routing test so the happy path exercises the real parse/return flow.
def _valid_payload():
    # Narration long enough to satisfy the duration length gate (a 30s request now
    # needs enough words to actually speak for 30s). ~16 words/scene × 5 ≈ 80 words.
    scenes = [
        {
            "scene_number": idx,
            "narration": f"Distinct scene {idx} moves the story forward with warm detail",
            "image_prompt": f"A clear single illustration for scene {idx}. "
                            f"[CHARACTERS_IN_SCENE: none] [VISUAL_STATE: scene {idx}]",
            "visual_tone": "neutral",
        }
        for idx in range(1, 6)
    ]
    return json.dumps({
        "title": "Contract Test",
        "character_sheet": "[NARRATOR]: neutral",
        "scenes": scenes,
    })


def _completion(content):
    resp = Mock()
    resp.choices = [Mock(message=Mock(content=content))]
    return resp


# The validators generate_script calls after parsing; patched to no-ops so these
# tests isolate the LLM-call / retry / fallback contract, not validator internals.
_VALIDATOR_PATCHES = [
    "validate_narration_subjects",
    "validate_opening_hook",
    "validate_ending_lesson",
    "validate_script_flow_and_repetition",
    "validate_korean_word_order",
]
_ASYNC_VALIDATOR_PATCHES = [
    "validate_script_semantics",
    "validate_korean_readability_and_naturalness",
]


class _BaseFallbackTest(unittest.IsolatedAsyncioTestCase):
    def _patched(self):
        """Return a list of active patchers (validators no-op'd)."""
        ctx = []
        for name in _VALIDATOR_PATCHES:
            ctx.append(patch(f"app.services.script_generator.{name}"))
        for name in _ASYNC_VALIDATOR_PATCHES:
            ctx.append(patch(f"app.services.script_generator.{name}", new=AsyncMock()))
        return ctx

    async def _run(self, mock_create, *, max_retries=0, mock_script_sentinel=None):
        patchers = self._patched()
        for p in patchers:
            p.start()
        self.addCleanup(lambda ps=patchers: [p.stop() for p in ps])

        create_patch = patch(
            "app.services.script_generator.client.chat.completions.create",
            new=mock_create,
        )
        create_patch.start()
        self.addCleanup(create_patch.stop)

        if mock_script_sentinel is not None:
            ms = patch(
                "app.services.script_generator._generate_mock_script",
                return_value=mock_script_sentinel,
            )
            self._mock_script = ms.start()
            self.addCleanup(ms.stop)
        else:
            self._mock_script = None

        return await generate_script(
            topic="contract smoke",
            language="en",
            # Short duration keeps the length gate low so the minimal fixture
            # payload passes — these tests exercise retry/mock/routing, not length.
            duration_seconds=10,
            max_retries=max_retries,
            voice_speed_factor=1.0,
        )


# ── 1. Normal first-call success ────────────────────────────────────────────
class Test01FirstCallSuccess(_BaseFallbackTest):
    async def test_first_call_success_returns_parsed_script(self):
        create = AsyncMock(return_value=_completion(_valid_payload()))
        script = await self._run(create)
        self.assertEqual(script.title, "Contract Test")
        self.assertEqual(create.await_count, 1)  # no retry needed


# ── 2. TRANSIENT: existing retry behaviour ──────────────────────────────────
class Test02TransientRetries(_BaseFallbackTest):
    async def test_transient_then_success_retries_and_succeeds(self):
        # A generic (non-quota/auth) error on attempt 1 -> retried; attempt 2 ok.
        create = AsyncMock(side_effect=[
            RuntimeError("temporary upstream 503 service unavailable"),
            _completion(_valid_payload()),
        ])
        script = await self._run(create, max_retries=1)
        self.assertEqual(script.title, "Contract Test")
        self.assertEqual(create.await_count, 2)  # retried once

    async def test_transient_does_not_trigger_mock_fallback(self):
        # "503 service unavailable" matches no quota/auth keyword -> no mock; and
        # with retries exhausted the loop raises rather than returning a mock.
        create = AsyncMock(side_effect=RuntimeError("503 service unavailable"))
        with self.assertRaises(Exception):
            await self._run(create, max_retries=0, mock_script_sentinel="MOCK")
        self.assertEqual(self._mock_script.call_count, 0)


# ── 3. RATE_LIMITED: triggers mock fallback (message contains 'rate limit') ──
# ── 4. AUTH: no mock (bare-message errors classify as UNKNOWN -> raise) ──────
class Test04Auth(_BaseFallbackTest):
    async def test_humanreadable_auth_message_does_NOT_trigger_mock(self):
        # A bare RuntimeError with no typed status classifies as UNKNOWN post-
        # migration, so no mock fires and the call raises. (The migration's own
        # AUTH-specific policy is covered by the Expected Contract, which drives
        # typed ErrorClass.AUTH; here we only assert "no silent mock".)
        create = AsyncMock(side_effect=RuntimeError("Incorrect API key provided"))
        with self.assertRaises(Exception):
            await self._run(create, max_retries=0, mock_script_sentinel="MOCK_AUTH")
        self.assertEqual(self._mock_script.call_count, 0)


# ── 5. A bare model-not-found *message* is UNKNOWN -> no mock (raises) ───────
class Test05ModelNotFoundMessage(_BaseFallbackTest):
    async def test_model_not_found_message_does_NOT_trigger_mock_fallback(self):
        # A bare RuntimeError whose text says "model does not exist" carries no
        # typed status, so it classifies as UNKNOWN (not MODEL_NOT_FOUND, which
        # requires a real NotFoundError/404). UNKNOWN blocks the mock -> raises.
        # (The typed-exception path is covered by the resilience contract.)
        create = AsyncMock(side_effect=RuntimeError(
            "The model `gpt-4o` does not exist or you do not have access to it."
        ))
        with self.assertRaises(Exception):
            await self._run(create, max_retries=0, mock_script_sentinel="MOCK_MNF")
        self.assertEqual(self._mock_script.call_count, 0)


# ── 6. BAD_REQUEST: no meaningless retry into a mock ────────────────────────
class Test06BadRequest(_BaseFallbackTest):
    async def test_bad_request_does_NOT_trigger_mock_fallback(self):
        create = AsyncMock(side_effect=RuntimeError("Invalid value for 'temperature'"))
        with self.assertRaises(Exception):
            await self._run(create, max_retries=0, mock_script_sentinel="MOCK_BR")
        self.assertEqual(self._mock_script.call_count, 0)


# ── 7. UNKNOWN: F4-pre makes no policy decision here ────────────────────────
class Test07Unknown(_BaseFallbackTest):
    async def test_unknown_error_is_not_classified_as_quota_or_auth(self):
        # An opaque error with no known keyword must not be treated as quota/auth
        # (no silent mock). Current behaviour: retried per max_retries, then raised.
        create = AsyncMock(side_effect=RuntimeError("something totally unexpected happened"))
        with self.assertRaises(Exception):
            await self._run(create, max_retries=0, mock_script_sentinel="MOCK_UNK")
        self.assertEqual(self._mock_script.call_count, 0)


# ── 9. All candidates exhausted -> raises (current single-model behaviour) ───
class Test09Exhaustion(_BaseFallbackTest):
    async def test_persistent_parse_failure_raises_after_retries(self):
        # Non-API failure (unparseable content) is retried then raised — there is
        # no candidate chain here yet, so exhaustion == the final raise.
        create = AsyncMock(return_value=_completion("this is not json at all"))
        with self.assertRaises(Exception):
            await self._run(create, max_retries=1)
        self.assertEqual(create.await_count, 2)  # initial + 1 retry


# ── 10. Happy-path model / prompt / output contract is unchanged ────────────
class Test10HappyPathContract(_BaseFallbackTest):
    async def test_model_and_output_contract(self):
        create = AsyncMock(return_value=_completion(_valid_payload()))
        script = await self._run(create)
        kwargs = create.await_args.kwargs
        # model: still the thinking model, chosen by the current call site.
        self.assertEqual(kwargs["model"], settings.thinking_model)
        # prompt: a system + user message pair is sent (system first).
        msgs = kwargs["messages"]
        self.assertEqual(msgs[0]["role"], "system")
        self.assertEqual(msgs[1]["role"], "user")
        # output: parsed Script with the payload's title and 5 scenes.
        self.assertEqual(script.title, "Contract Test")
        self.assertEqual(len(script.scenes), 5)

    async def test_json_response_format_is_requested(self):
        create = AsyncMock(return_value=_completion(_valid_payload()))
        await self._run(create)
        self.assertEqual(
            create.await_args.kwargs.get("response_format"), {"type": "json_object"}
        )


if __name__ == "__main__":
    unittest.main()
