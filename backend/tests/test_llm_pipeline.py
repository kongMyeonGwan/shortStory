import unittest

from app.services.llm import metrics
from app.services.llm.breaker import CircuitBreaker
from app.services.llm.client import AIClient
from app.services.llm.errors import AllProvidersExhausted, ErrorClass
from app.services.llm.pipeline import CallContext, ExecutionPipeline
from app.services.llm.providers.base import ProviderResponse
from app.services.llm.resolver import Candidate, Resolver


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class _FakeError(Exception):
    """Carries a status_code the way an SDK error would, for classification."""
    def __init__(self, status_code=None):
        super().__init__("fake")
        self.status_code = status_code
        self.body = None


class _FakeProvider:
    """Scripted chat provider: each call pops the next behaviour from ``script``.

    A behaviour is either a str (returned as text) or an Exception (raised).
    ``classify`` maps exceptions to ErrorClass for the pipeline.
    """
    name = "openai"

    def __init__(self, script, classify=None):
        self._script = list(script)
        self.calls = []
        self._classify = classify or (lambda e: ErrorClass.TRANSIENT)

    async def chat(self, model, messages, **kwargs):
        self.calls.append(model)
        behaviour = self._script.pop(0)
        if isinstance(behaviour, Exception):
            raise behaviour
        return ProviderResponse(text=behaviour, http_status=200)

    def classify_error(self, exc):
        return self._classify(exc)


def _chain(*models):
    return [Candidate("openai", m) for m in models]


class TestPipelineHappyPath(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        metrics.clear_job_metrics("jobP")
        self.addCleanup(metrics.clear_job_metrics, "jobP")

    async def test_first_candidate_success_no_fallback(self):
        prov = _FakeProvider(["ok-text"])
        pipe = ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock()))
        resp = await pipe.execute_chat(
            providers={"openai": prov}, chain=_chain("gpt-4o", "gpt-4.1"),
            messages=[{"role": "user", "content": "hi"}],
            context=CallContext(role="thinking", job_id="jobP"),
        )
        self.assertEqual(resp.text, "ok-text")
        self.assertEqual(prov.calls, ["gpt-4o"])  # never touched fallback
        recs = metrics.get_job_metrics("jobP")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["outcome"], "success")


class TestPipelineFallback(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        metrics.clear_job_metrics("jobF")
        self.addCleanup(metrics.clear_job_metrics, "jobF")

    async def test_model_not_found_falls_back_to_next_candidate(self):
        # First model raises a model-not-found (MODEL_NOT_FOUND); second succeeds.
        err = _FakeError(status_code=404)
        prov = _FakeProvider(
            [err, "recovered"],
            classify=lambda e: ErrorClass.MODEL_NOT_FOUND,
        )
        pipe = ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock()))
        resp = await pipe.execute_chat(
            providers={"openai": prov}, chain=_chain("gpt-4o", "gpt-4.1"),
            messages=[{"role": "user", "content": "hi"}],
            context=CallContext(role="thinking", job_id="jobF"),
        )
        self.assertEqual(resp.text, "recovered")
        self.assertEqual(prov.calls, ["gpt-4o", "gpt-4.1"])
        recs = metrics.get_job_metrics("jobF")
        self.assertEqual([r["outcome"] for r in recs], ["fallback", "success"])
        self.assertEqual(recs[0]["error_class"], "MODEL_NOT_FOUND")
        self.assertEqual(recs[1]["fallback_count"], 1)

    async def test_not_found_model_is_skipped_on_subsequent_call(self):
        # After a MODEL_NOT_FOUND failure the breaker excludes that model, so a later
        # call skips it as 'blocked' without invoking the provider for it.
        breaker = CircuitBreaker(clock=_Clock())
        prov = _FakeProvider(
            [_FakeError(404), "ok1", "ok2"],
            classify=lambda e: ErrorClass.MODEL_NOT_FOUND,
        )
        pipe = ExecutionPipeline(breaker=breaker)
        await pipe.execute_chat(
            providers={"openai": prov}, chain=_chain("gpt-4o", "gpt-4.1"),
            messages=[{"role": "user", "content": "hi"}],
            context=CallContext(role="thinking", job_id="jobF"),
        )
        prov.calls.clear()
        resp = await pipe.execute_chat(
            providers={"openai": prov}, chain=_chain("gpt-4o", "gpt-4.1"),
            messages=[{"role": "user", "content": "hi"}],
            context=CallContext(role="thinking", job_id="jobF"),
        )
        self.assertEqual(resp.text, "ok2")
        self.assertEqual(prov.calls, ["gpt-4.1"])  # gpt-4o skipped (breaker OPEN)


class TestPipelineExhaustion(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        metrics.clear_job_metrics("jobX")
        self.addCleanup(metrics.clear_job_metrics, "jobX")

    async def test_all_candidates_fail_raises_exhausted(self):
        prov = _FakeProvider(
            [_FakeError(500), _FakeError(500)],
            classify=lambda e: ErrorClass.TRANSIENT,
        )
        pipe = ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock()))
        with self.assertRaises(AllProvidersExhausted) as ctx:
            await pipe.execute_chat(
                providers={"openai": prov}, chain=_chain("gpt-4o", "gpt-4.1"),
                messages=[{"role": "user", "content": "hi"}],
                context=CallContext(role="thinking", job_id="jobX"),
            )
        self.assertEqual(ctx.exception.role, "thinking")
        recs = metrics.get_job_metrics("jobX")
        self.assertEqual([r["outcome"] for r in recs], ["fallback", "exhausted"])

    async def test_empty_chain_exhausts_with_no_attempts(self):
        pipe = ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock()))
        with self.assertRaises(AllProvidersExhausted) as ctx:
            await pipe.execute_chat(
                providers={"openai": _FakeProvider([])}, chain=[],
                messages=[{"role": "user", "content": "hi"}],
                context=CallContext(role="nope", job_id="jobX"),
            )
        self.assertEqual(ctx.exception.attempts, [])

    async def test_missing_provider_is_blocked_then_falls_back(self):
        # First candidate names an unregistered provider -> blocked; second works.
        prov = _FakeProvider(["ok"])
        pipe = ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock()))
        chain = [Candidate("ghost", "x"), Candidate("openai", "gpt-4o")]
        resp = await pipe.execute_chat(
            providers={"openai": prov}, chain=chain,
            messages=[{"role": "user", "content": "hi"}],
            context=CallContext(role="thinking", job_id="jobX"),
        )
        self.assertEqual(resp.text, "ok")
        recs = metrics.get_job_metrics("jobX")
        self.assertEqual(recs[0]["outcome"], "blocked")
        self.assertEqual(recs[1]["outcome"], "success")


class TestAIClientThinWiring(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        metrics.clear_job_metrics("jobC")
        self.addCleanup(metrics.clear_job_metrics, "jobC")

    async def test_client_resolves_role_and_delegates(self):
        prov = _FakeProvider(["client-ok"])
        resolver = Resolver(env={"LLM_ROLE_THINKING": "openai:gpt-4o,openai:gpt-4.1"})
        pipe = ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock()))
        client = AIClient(providers={"openai": prov}, resolver=resolver, pipeline=pipe)
        resp = await client.chat(
            role="thinking", messages=[{"role": "user", "content": "hi"}], job_id="jobC",
        )
        self.assertEqual(resp.text, "client-ok")
        self.assertEqual(prov.calls, ["gpt-4o"])

    async def test_client_provider_independent_without_openai_sdk(self):
        # A pure fake provider drives the whole client with no openai import / key.
        prov = _FakeProvider([_FakeError(404), "second"],
                             classify=lambda e: ErrorClass.MODEL_NOT_FOUND)
        resolver = Resolver(env={"LLM_ROLE_THINKING": "openai:a,openai:b"})
        client = AIClient(providers={"openai": prov}, resolver=resolver,
                          pipeline=ExecutionPipeline(breaker=CircuitBreaker(clock=_Clock())))
        resp = await client.chat(role="thinking", messages=[{"role": "user", "content": "x"}])
        self.assertEqual(resp.text, "second")


if __name__ == "__main__":
    unittest.main()
