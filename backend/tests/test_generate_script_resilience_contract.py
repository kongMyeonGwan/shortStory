"""EXPECTED contract for generate_script after the F4-pre ErrorClass migration.

This is the *target* behaviour (written before the migration; it fails until the
migration lands). It replaces the string-matching classifier with ErrorClass-based
handling and fixes the two legacy bugs:

  * MODEL_NOT_FOUND no longer means "give up / no mock" — it moves to the Resolver's
    NEXT candidate first, and only if EVERY candidate is exhausted does the mock
    safety net (or a raise) apply.
  * Classification is by ErrorClass (from the provider), never by str(exc) keywords.

Final-safety-net (mock) policy (approved):
  * Mock fires ONLY when providers are exhausted AND the terminal ErrorClass is one
    of MODEL_NOT_FOUND / RATE_LIMITED / TRANSIENT.
  * Mock does NOT fire for AUTH / BAD_REQUEST / UNKNOWN -> AllProvidersExhausted
    propagates (operator/F4 problem).
  * A mock result carries is_mock / mock_reason / provider_chain /
    exhausted_providers so n8n can tell it apart from a real success.
"""
import json
import unittest
from unittest.mock import AsyncMock, patch

from app.services import script_generator
from app.services.script_generator import generate_script
from app.services.llm import AIClient, ExecutionPipeline, CircuitBreaker
from app.services.llm.errors import AllProvidersExhausted, ErrorClass
from app.services.llm.providers.base import ProviderResponse
from app.services.llm.resolver import Candidate, Resolver


def _valid_payload():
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
    return json.dumps({"title": "Resilient Test", "character_sheet": "[NARRATOR]: neutral", "scenes": scenes})


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _FakeChatProvider:
    """Typed fake: each call pops the next behaviour; str -> text, ErrorClass ->
    raise a marked exception the provider classifies to that ErrorClass."""
    name = "openai"

    def __init__(self, script):
        self._script = list(script)
        self.calls = []

    async def chat(self, model, messages, **kwargs):
        self.calls.append(model)
        item = self._script.pop(0)
        if isinstance(item, ErrorClass):
            exc = RuntimeError(f"typed:{item.value}")
            exc._error_class = item
            raise exc
        return ProviderResponse(text=item, http_status=200)

    def classify_error(self, exc):
        return getattr(exc, "_error_class", ErrorClass.UNKNOWN)


def _install_client(test, behaviours, chain=("gpt-4o", "gpt-4.1")):
    """Patch script_generator.ai_client with a single-provider typed fake."""
    prov = _FakeChatProvider(behaviours)
    resolver = Resolver(env={"LLM_ROLE_THINKING": ",".join(f"openai:{m}" for m in chain)})
    client = AIClient(
        providers={"openai": prov},
        resolver=resolver,
        pipeline=ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock())),
    )
    p = patch.object(script_generator, "ai_client", client)
    p.start()
    test.addCleanup(p.stop)
    return prov


class _NamedFakeProvider(_FakeChatProvider):
    """A typed fake whose provider name is set per-instance (for multi-provider
    fallback scenarios where AUTH must scope to one provider only)."""
    def __init__(self, name, script):
        super().__init__(script)
        self.name = name


def _install_multi(test, steps):
    """Install a client whose resolver chain spans multiple providers.

    ``steps`` is a list of (provider_name, model, behaviour) — behaviour is an
    ErrorClass (raise) or a str (return text). One provider object is created per
    distinct provider name and fed its steps in chain order.
    """
    chain = [f"{p}:{m}" for (p, m, _) in steps]
    per_provider: dict[str, list] = {}
    for (p, _m, b) in steps:
        per_provider.setdefault(p, []).append(b)
    providers = {name: _NamedFakeProvider(name, beh) for name, beh in per_provider.items()}
    resolver = Resolver(env={"LLM_ROLE_THINKING": ",".join(chain)})
    client = AIClient(
        providers=providers,
        resolver=resolver,
        pipeline=ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock())),
    )
    p = patch.object(script_generator, "ai_client", client)
    p.start()
    test.addCleanup(p.stop)
    return providers


class _Base(unittest.IsolatedAsyncioTestCase):
    def _patch_validators(self):
        for name in ["validate_narration_subjects", "validate_opening_hook",
                     "validate_ending_lesson", "validate_script_flow_and_repetition",
                     "validate_korean_word_order"]:
            p = patch(f"app.services.script_generator.{name}"); p.start(); self.addCleanup(p.stop)
        for name in ["validate_script_semantics", "validate_korean_readability_and_naturalness"]:
            p = patch(f"app.services.script_generator.{name}", new=AsyncMock()); p.start(); self.addCleanup(p.stop)

    async def _gen(self, max_retries=0):
        self._patch_validators()
        # Short duration keeps the length gate low; these tests exercise the
        # ErrorClass-based fallback/mock policy, not narration length.
        return await generate_script(topic="resilience", language="en",
                                     duration_seconds=10, max_retries=max_retries,
                                     voice_speed_factor=1.0)


class TestModelNotFoundFallsBackToNextCandidate(_Base):
    async def test_model_not_found_moves_to_next_candidate_not_mock(self):
        prov = _install_client(self, [ErrorClass.MODEL_NOT_FOUND, _valid_payload()])
        script = await self._gen()
        self.assertFalse(script.is_mock)             # real success, not a mock
        self.assertEqual(script.title, "Resilient Test")
        self.assertEqual(prov.calls, ["gpt-4o", "gpt-4.1"])  # advanced to fallback


class TestMockOnlyWhenExhaustedWithAllowedClass(_Base):
    async def test_all_not_found_exhausts_then_mock_with_metadata(self):
        _install_client(self, [ErrorClass.MODEL_NOT_FOUND, ErrorClass.MODEL_NOT_FOUND])
        script = await self._gen()
        self.assertTrue(script.is_mock)
        self.assertEqual(script.mock_reason, "MODEL_NOT_FOUND")
        self.assertEqual(script.provider_chain, ["openai:gpt-4o", "openai:gpt-4.1"])
        self.assertEqual(script.exhausted_providers, ["openai:gpt-4o", "openai:gpt-4.1"])

    async def test_rate_limited_exhaustion_produces_mock(self):
        _install_client(self, [ErrorClass.RATE_LIMITED, ErrorClass.RATE_LIMITED])
        script = await self._gen()
        self.assertTrue(script.is_mock)
        self.assertEqual(script.mock_reason, "RATE_LIMITED")

    async def test_transient_exhaustion_produces_mock(self):
        _install_client(self, [ErrorClass.TRANSIENT, ErrorClass.TRANSIENT])
        script = await self._gen()
        self.assertTrue(script.is_mock)
        self.assertEqual(script.mock_reason, "TRANSIENT")


class TestNoMockForOperatorErrors(_Base):
    async def test_auth_exhaustion_raises_no_mock(self):
        _install_client(self, [ErrorClass.AUTH, ErrorClass.AUTH])
        with self.assertRaises(AllProvidersExhausted) as ctx:
            await self._gen()
        self.assertEqual(ctx.exception.terminal_error_class, "AUTH")

    async def test_bad_request_exhaustion_raises_no_mock(self):
        _install_client(self, [ErrorClass.BAD_REQUEST, ErrorClass.BAD_REQUEST])
        with self.assertRaises(AllProvidersExhausted):
            await self._gen()

    async def test_unknown_exhaustion_raises_no_mock(self):
        _install_client(self, [ErrorClass.UNKNOWN, ErrorClass.UNKNOWN])
        with self.assertRaises(AllProvidersExhausted):
            await self._gen()


class TestNormalSuccessContractUnchanged(_Base):
    async def test_first_candidate_success_is_not_mock(self):
        prov = _install_client(self, [_valid_payload()])
        script = await self._gen()
        self.assertFalse(script.is_mock)
        self.assertIsNone(script.mock_reason)
        self.assertEqual(script.title, "Resilient Test")
        self.assertEqual(len(script.scenes), 5)
        self.assertEqual(prov.calls, ["gpt-4o"])  # no fallback needed


class TestMixedPolicyHistoryAware(_Base):
    """The mock decision now analyses the WHOLE attempt history, not just the
    terminal class (see mock_policy.evaluate_mock_eligibility)."""

    async def test_eligible_then_same_provider_auth_still_allows_mock(self):
        # openai:gpt-4o MODEL_NOT_FOUND (model-scoped) then openai:gpt-4.1 AUTH.
        # AUTH is provider-scoped and an eligible failure (MODEL_NOT_FOUND) exists,
        # so the history-aware policy ALLOWS the mock — unlike the old terminal-
        # only rule which blocked because the terminal class was AUTH.
        _install_client(self, [ErrorClass.MODEL_NOT_FOUND, ErrorClass.AUTH])
        script = await self._gen()
        self.assertTrue(script.is_mock)

    async def test_bad_request_anywhere_blocks_even_with_eligible(self):
        _install_client(self, [ErrorClass.BAD_REQUEST, ErrorClass.TRANSIENT])
        with self.assertRaises(AllProvidersExhausted):
            await self._gen()


# ── Requested regression matrix A–G (history-aware mock policy) ──────────────
class TestMockPolicyRegressionMatrix(_Base):
    async def test_A_openai_auth_then_other_transient_allows_mock(self):
        _install_multi(self, [
            ("openai", "gpt-4o", ErrorClass.AUTH),
            ("other", "m2", ErrorClass.TRANSIENT),
        ])
        script = await self._gen()
        self.assertTrue(script.is_mock)  # AUTH on openai tolerated; other=TRANSIENT eligible

    async def test_B_openai_auth_only_blocks_mock(self):
        _install_multi(self, [("openai", "gpt-4o", ErrorClass.AUTH)])
        with self.assertRaises(AllProvidersExhausted):
            await self._gen()

    async def test_C_bad_request_then_other_transient_blocks_mock(self):
        _install_multi(self, [
            ("openai", "gpt-4o", ErrorClass.BAD_REQUEST),
            ("other", "m2", ErrorClass.TRANSIENT),
        ])
        with self.assertRaises(AllProvidersExhausted):
            await self._gen()

    async def test_D_unknown_then_other_rate_limited_blocks_mock(self):
        _install_multi(self, [
            ("openai", "gpt-4o", ErrorClass.UNKNOWN),
            ("other", "m2", ErrorClass.RATE_LIMITED),
        ])
        with self.assertRaises(AllProvidersExhausted):
            await self._gen()

    async def test_E_model_not_found_plus_transient_allows_mock(self):
        _install_multi(self, [
            ("openai", "gpt-4o", ErrorClass.MODEL_NOT_FOUND),
            ("openai", "gpt-4.1", ErrorClass.TRANSIENT),
        ])
        script = await self._gen()
        self.assertTrue(script.is_mock)

    async def test_F_rate_limited_plus_transient_allows_mock(self):
        _install_multi(self, [
            ("openai", "gpt-4o", ErrorClass.RATE_LIMITED),
            ("other", "m2", ErrorClass.TRANSIENT),
        ])
        script = await self._gen()
        self.assertTrue(script.is_mock)

    async def test_G_same_history_same_decision(self):
        from app.services.llm.mock_policy import evaluate_mock_eligibility
        history = [
            {"provider": "openai", "model": "gpt-4o", "error_class": "AUTH", "outcome": "failed"},
            {"provider": "other", "model": "m2", "error_class": "TRANSIENT", "outcome": "failed"},
        ]
        self.assertEqual(
            evaluate_mock_eligibility(history),
            evaluate_mock_eligibility(list(history)),
        )


if __name__ == "__main__":
    unittest.main()
