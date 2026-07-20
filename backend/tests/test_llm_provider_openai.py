import unittest
from unittest.mock import AsyncMock, Mock

from app.services.llm.errors import ErrorClass
from app.services.llm.providers.openai import OpenAIChatProvider


class _FakeOpenAI:
    """Minimal AsyncOpenAI shape: .chat.completions.create is an AsyncMock."""
    def __init__(self, create):
        self.chat = Mock()
        self.chat.completions = Mock()
        self.chat.completions.create = create


def _completion(content):
    resp = Mock()
    resp.choices = [Mock(message=Mock(content=content))]
    return resp


class TestOpenAIChatProvider(unittest.IsolatedAsyncioTestCase):
    async def test_chat_returns_text_and_passes_kwargs(self):
        create = AsyncMock(return_value=_completion("hello"))
        prov = OpenAIChatProvider(_FakeOpenAI(create))
        resp = await prov.chat("gpt-4o", [{"role": "user", "content": "hi"}], temperature=0.7)
        self.assertEqual(resp.text, "hello")
        self.assertEqual(create.await_args.kwargs["model"], "gpt-4o")
        self.assertEqual(create.await_args.kwargs["temperature"], 0.7)

    async def test_chat_tolerates_missing_content(self):
        resp_obj = Mock()
        resp_obj.choices = []
        prov = OpenAIChatProvider(_FakeOpenAI(AsyncMock(return_value=resp_obj)))
        resp = await prov.chat("gpt-4o", [{"role": "user", "content": "hi"}])
        self.assertIsNone(resp.text)

    def test_classify_error_delegates_to_shared_classifier(self):
        prov = OpenAIChatProvider(_FakeOpenAI(AsyncMock()))

        class _Timeoutish(Exception):
            pass
        _Timeoutish.__name__ = "APITimeoutError"
        # No status attr -> classifier uses name-based timeout detection -> TRANSIENT.
        self.assertEqual(prov.classify_error(_Timeoutish()), ErrorClass.TRANSIENT)

    async def test_provider_holds_no_retry_logic(self):
        # The provider makes exactly one SDK call; retry/fallback is the pipeline's.
        create = AsyncMock(side_effect=RuntimeError("boom"))
        prov = OpenAIChatProvider(_FakeOpenAI(create))
        with self.assertRaises(RuntimeError):
            await prov.chat("gpt-4o", [{"role": "user", "content": "hi"}])
        self.assertEqual(create.await_count, 1)


if __name__ == "__main__":
    unittest.main()
