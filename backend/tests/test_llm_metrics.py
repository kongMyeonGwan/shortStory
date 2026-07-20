import unittest

from app.services.llm import metrics
from app.services.llm.metrics import (
    CallMetric,
    REQUIRED_FIELDS,
    EMITTED_FIELDS,
    EVENT_VERSION,
)


def _metric(**over):
    base = dict(
        job_id="job1", request_id="req1", role="thinking", capability="chat",
        provider="openai", model="gpt-4o", attempt=1, candidate_index=0,
        fallback_count=0, latency_ms=42.0, http_status=200, exception_type=None,
        error_class=None, breaker_state="CLOSED", outcome="success",
    )
    base.update(over)
    return CallMetric(**base)


class TestCallMetric(unittest.TestCase):
    def setUp(self):
        metrics.clear_job_metrics("job1")
        self.addCleanup(metrics.clear_job_metrics, "job1")

    def test_all_required_fields_present(self):
        d = _metric().to_dict()
        for field in REQUIRED_FIELDS:
            self.assertIn(field, d)
        self.assertEqual(len(REQUIRED_FIELDS), 15)

    def test_record_appends_to_job_sink(self):
        metrics.record(_metric())
        metrics.record(_metric(outcome="fallback", fallback_count=1, candidate_index=1))
        got = metrics.get_job_metrics("job1")
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["outcome"], "success")
        self.assertEqual(got[1]["fallback_count"], 1)

    def test_only_whitelisted_fields_are_emitted(self):
        metrics.record(_metric())
        rec = metrics.get_job_metrics("job1")[0]
        # Emitted record = required payload fields + the event_version envelope.
        self.assertEqual(set(rec.keys()), set(EMITTED_FIELDS))

    def test_event_version_is_emitted(self):
        metrics.record(_metric())
        rec = metrics.get_job_metrics("job1")[0]
        self.assertIn("event_version", rec)
        self.assertEqual(rec["event_version"], EVENT_VERSION)
        # event_version is an envelope, not one of the 15 required payload fields.
        self.assertNotIn("event_version", REQUIRED_FIELDS)

    def test_no_prompt_or_secret_field_names(self):
        # Guard: the schema must not carry anything that could hold prompt/key/PII.
        forbidden = {"messages", "prompt", "api_key", "authorization", "text", "input", "content"}
        self.assertEqual(forbidden & set(REQUIRED_FIELDS), set())

    def test_recording_never_raises(self):
        # A malformed/non-serializable extra must not break record(); best-effort.
        class Bad:
            def __repr__(self):
                raise RuntimeError("boom")
        # http_status carries a non-JSON-serializable object -> json.dumps would fail
        # inside record(), but record must swallow it.
        try:
            metrics.record(_metric(http_status=Bad()))
        except Exception as e:  # pragma: no cover
            self.fail(f"record raised: {e}")

    def test_summarize_job_metrics(self):
        metrics.record(_metric(outcome="fallback", error_class="TRANSIENT", fallback_count=1))
        metrics.record(_metric(outcome="success"))
        metrics.record(_metric(outcome="exhausted", error_class="MODEL_NOT_FOUND", provider="openai"))
        summary = metrics.summarize_job_metrics("job1")
        self.assertEqual(summary["total_calls"], 3)
        self.assertEqual(summary["by_outcome"]["success"], 1)
        self.assertEqual(summary["by_outcome"]["fallback"], 1)
        self.assertEqual(summary["by_outcome"]["exhausted"], 1)
        self.assertEqual(summary["by_error_class"]["TRANSIENT"], 1)
        self.assertEqual(summary["by_error_class"]["MODEL_NOT_FOUND"], 1)
        self.assertEqual(summary["total_fallback_count"], 1)

    def test_clear_job_metrics(self):
        metrics.record(_metric())
        metrics.clear_job_metrics("job1")
        self.assertEqual(metrics.get_job_metrics("job1"), [])

    def test_no_job_id_still_logs_without_sink(self):
        # A metric without job_id logs but is not attached to any job sink.
        metrics.record(_metric(job_id=None))
        self.assertEqual(metrics.get_job_metrics("job1"), [])


if __name__ == "__main__":
    unittest.main()
