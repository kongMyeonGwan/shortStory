import unittest

from app.services.llm.errors import (
    AllProvidersExhausted,
    ErrorClass,
    ProviderCallError,
    classify_elevenlabs_error,
    classify_openai_error,
    classify_status_code,
)


class _FakeStatusError(Exception):
    """Stand-in for an SDK exception exposing status_code/body (elevenlabs shape)."""
    def __init__(self, status_code=None, body=None):
        self.status_code = status_code
        self.body = body
        super().__init__(f"status={status_code}")


class TestClassifyStatusCode(unittest.TestCase):
    def test_bare_404_is_model_not_found(self):
        # Revised after live measurement (2026-07-11): a 404 means the model id did
        # not resolve. The API never says *why* (retired / no-access / typo all look
        # identical), so we classify the fact reported: MODEL_NOT_FOUND — not UNKNOWN,
        # and without asserting "retired".
        self.assertEqual(classify_status_code(404), ErrorClass.MODEL_NOT_FOUND)

    def test_404_with_model_not_found_body_is_model_not_found(self):
        body = {"error": {"code": "model_not_found"}}
        self.assertEqual(classify_status_code(404, body=body), ErrorClass.MODEL_NOT_FOUND)

    def test_429_is_rate_limited(self):
        self.assertEqual(classify_status_code(429), ErrorClass.RATE_LIMITED)

    def test_401_403_are_auth(self):
        self.assertEqual(classify_status_code(401), ErrorClass.AUTH)
        self.assertEqual(classify_status_code(403), ErrorClass.AUTH)

    def test_5xx_is_transient(self):
        for s in (500, 502, 503, 529):
            self.assertEqual(classify_status_code(s), ErrorClass.TRANSIENT)

    def test_400_is_bad_request(self):
        self.assertEqual(classify_status_code(400), ErrorClass.BAD_REQUEST)
        self.assertEqual(classify_status_code(422), ErrorClass.BAD_REQUEST)

    def test_400_with_model_not_found_body_is_model_not_found(self):
        body = {"error": {"code": "model_not_found", "type": "invalid_request_error"}}
        self.assertEqual(classify_status_code(400, body=body), ErrorClass.MODEL_NOT_FOUND)

    def test_none_status_is_unknown(self):
        self.assertEqual(classify_status_code(None), ErrorClass.UNKNOWN)


class TestClassifyOpenAI(unittest.TestCase):
    def test_notfound_with_model_not_found_body_is_model_not_found(self):
        from openai import NotFoundError
        exc = self._make(NotFoundError, 404, {"error": {"code": "model_not_found"}})
        self.assertEqual(classify_openai_error(exc), ErrorClass.MODEL_NOT_FOUND)

    def test_bare_notfound_is_model_not_found(self):
        # Measured: a real OpenAI 404 carries an empty error body (code/type None).
        # A NotFoundError therefore classifies as MODEL_NOT_FOUND on its own — the
        # id did not resolve — without needing a structured body signal.
        from openai import NotFoundError
        exc = self._make(NotFoundError, 404, {"error": {"code": None, "type": None}})
        self.assertEqual(classify_openai_error(exc), ErrorClass.MODEL_NOT_FOUND)

    def test_notfound_with_empty_body_is_model_not_found(self):
        # The exact shape observed in production probes: 404, body None.
        from openai import NotFoundError
        exc = self._make(NotFoundError, 404, None)
        self.assertEqual(classify_openai_error(exc), ErrorClass.MODEL_NOT_FOUND)

    def test_ratelimit_type(self):
        from openai import RateLimitError
        exc = self._make(RateLimitError, 429)
        self.assertEqual(classify_openai_error(exc), ErrorClass.RATE_LIMITED)

    def test_auth_type(self):
        from openai import AuthenticationError
        exc = self._make(AuthenticationError, 401)
        self.assertEqual(classify_openai_error(exc), ErrorClass.AUTH)

    def test_permission_denied_is_auth(self):
        from openai import PermissionDeniedError
        exc = self._make(PermissionDeniedError, 403)
        self.assertEqual(classify_openai_error(exc), ErrorClass.AUTH)

    def test_timeout_is_transient(self):
        from openai import APITimeoutError
        import httpx
        exc = APITimeoutError(request=httpx.Request("POST", "https://api.openai.com/v1/x"))
        self.assertEqual(classify_openai_error(exc), ErrorClass.TRANSIENT)

    def test_badrequest_with_model_not_found_body_is_model_not_found(self):
        from openai import BadRequestError
        exc = self._make(BadRequestError, 400, {"error": {"type": "model_not_found"}})
        self.assertEqual(classify_openai_error(exc), ErrorClass.MODEL_NOT_FOUND)

    def test_badrequest_plain_is_bad_request(self):
        from openai import BadRequestError
        exc = self._make(BadRequestError, 400, {"error": {"code": "invalid_value"}})
        self.assertEqual(classify_openai_error(exc), ErrorClass.BAD_REQUEST)

    def test_unknown_exception_is_unknown(self):
        self.assertEqual(classify_openai_error(ValueError("boom")), ErrorClass.UNKNOWN)

    @staticmethod
    def _make(cls, status, body=None):
        import httpx
        response = httpx.Response(status, request=httpx.Request("POST", "https://api.openai.com/v1/x"))
        return cls("err", response=response, body=body)


class TestClassifyElevenLabs(unittest.TestCase):
    def test_status_based(self):
        # A 404 (model id not resolved) classifies as MODEL_NOT_FOUND, consistent
        # with the OpenAI path — status alone carries the not-found fact.
        self.assertEqual(classify_elevenlabs_error(_FakeStatusError(404)), ErrorClass.MODEL_NOT_FOUND)
        self.assertEqual(classify_elevenlabs_error(_FakeStatusError(429)), ErrorClass.RATE_LIMITED)
        self.assertEqual(classify_elevenlabs_error(_FakeStatusError(401)), ErrorClass.AUTH)
        self.assertEqual(classify_elevenlabs_error(_FakeStatusError(503)), ErrorClass.TRANSIENT)

    def test_404_with_model_not_found_body_is_model_not_found(self):
        exc = _FakeStatusError(404, body={"error": {"type": "model_not_found"}})
        self.assertEqual(classify_elevenlabs_error(exc), ErrorClass.MODEL_NOT_FOUND)

    def test_real_elevenlabs_apierror_bare_404_is_model_not_found(self):
        from elevenlabs.core.api_error import ApiError
        self.assertEqual(classify_elevenlabs_error(ApiError(status_code=404)), ErrorClass.MODEL_NOT_FOUND)

    def test_no_status_is_unknown(self):
        self.assertEqual(classify_elevenlabs_error(_FakeStatusError(None)), ErrorClass.UNKNOWN)

    def test_timeout_name_detected(self):
        class ConnectTimeout(Exception):
            pass
        self.assertEqual(classify_elevenlabs_error(ConnectTimeout()), ErrorClass.TRANSIENT)


class TestErrorObjects(unittest.TestCase):
    def test_provider_call_error_carries_context_no_secrets(self):
        err = ProviderCallError(
            ErrorClass.MODEL_NOT_FOUND, provider="openai", model="gpt-4o",
            http_status=404, exception_type="NotFoundError",
        )
        self.assertEqual(err.error_class, ErrorClass.MODEL_NOT_FOUND)
        self.assertEqual(err.provider, "openai")
        self.assertEqual(err.model, "gpt-4o")
        self.assertEqual(err.http_status, 404)
        self.assertEqual(err.exception_type, "NotFoundError")

    def test_all_providers_exhausted_summarizes(self):
        attempts = [
            {"provider": "openai", "model": "gpt-4o", "error_class": "MODEL_NOT_FOUND"},
            {"provider": "openai", "model": "gpt-4.1", "error_class": "RATE_LIMITED"},
        ]
        exc = AllProvidersExhausted("thinking", attempts)
        self.assertEqual(exc.role, "thinking")
        self.assertEqual(len(exc.attempts), 2)
        self.assertIn("RATE_LIMITED", str(exc))


if __name__ == "__main__":
    unittest.main()
