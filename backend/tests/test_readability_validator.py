import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.config import settings
from app.services.script_generator import validate_korean_readability_and_naturalness


class TestKoreanReadabilityValidator(unittest.IsolatedAsyncioTestCase):
    async def test_low_readability_score_does_not_raise(self):
        response = Mock()
        response.choices = [Mock(message=Mock(content='{"naturalness_score": 20, "reason": "broken"}'))]

        mock_create = AsyncMock(return_value=response)
        with patch("app.services.script_generator.client.chat.completions.create", new=mock_create):
            await validate_korean_readability_and_naturalness(
                scenes=[{"scene_number": 1, "narration": "황금과 보석을\n\n결심했어요\n\n모두 나누어주기로"}],
                topic="행복한 왕자",
                bypass_validation=False,
            )

        self.assertEqual(mock_create.await_args.kwargs["model"], settings.formatting_model)

    async def test_broken_grammar_raises_on_non_final_attempt(self):
        # The LLM flags broken Korean grammar (e.g. a dangling '않아도'); on a
        # non-final attempt this must raise so the retry loop regenerates.
        response = Mock()
        response.choices = [Mock(message=Mock(
            content='{"naturalness_score": 40, "has_broken_grammar": true, "reason": "않아도 앞 본용언 없음 - 비문"}'
        ))]
        mock_create = AsyncMock(return_value=response)
        with patch("app.services.script_generator.client.chat.completions.create", new=mock_create):
            with self.assertRaises(ValueError):
                await validate_korean_readability_and_naturalness(
                    scenes=[{"scene_number": 1, "narration": "눈을 뜰 수만 있다면\n\n않아도 괜찮아"}],
                    topic="백설공주",
                    bypass_validation=False,
                    is_final_attempt=False,
                )

    async def test_broken_grammar_does_not_raise_on_final_attempt(self):
        # On the final attempt we stay advisory: a slightly-off script beats no
        # video, so broken grammar is logged but not raised.
        response = Mock()
        response.choices = [Mock(message=Mock(
            content='{"naturalness_score": 40, "has_broken_grammar": true, "reason": "비문"}'
        ))]
        mock_create = AsyncMock(return_value=response)
        with patch("app.services.script_generator.client.chat.completions.create", new=mock_create):
            await validate_korean_readability_and_naturalness(
                scenes=[{"scene_number": 1, "narration": "눈을 뜰 수만 있다면\n\n않아도 괜찮아"}],
                topic="백설공주",
                bypass_validation=False,
                is_final_attempt=True,
            )

    async def test_good_grammar_does_not_raise(self):
        # Natural short-form phrasing (grammatically fine) must pass even on a
        # non-final attempt — no false positive.
        response = Mock()
        response.choices = [Mock(message=Mock(
            content='{"naturalness_score": 95, "has_broken_grammar": false, "reason": "자연스러움"}'
        ))]
        mock_create = AsyncMock(return_value=response)
        with patch("app.services.script_generator.client.chat.completions.create", new=mock_create):
            await validate_korean_readability_and_naturalness(
                scenes=[{"scene_number": 1, "narration": "왕자는 보석을\n\n나누어주었어요"}],
                topic="행복한 왕자",
                bypass_validation=False,
                is_final_attempt=False,
            )

    async def test_deterministic_invalid_korean_phrases_raise_before_llm(self):
        bad_cards = ["행복해했습니다", "눈 가난한", "갔다오", "가치 그것을", "것이라고였죠"]
        for card in bad_cards:
            with self.subTest(card=card):
                with patch("app.services.script_generator.client.chat.completions.create", new=AsyncMock()) as mock_create:
                    with self.assertRaises(ValueError):
                        await validate_korean_readability_and_naturalness(
                            scenes=[{"scene_number": 1, "narration": card}],
                            topic="행복한 왕자",
                            bypass_validation=False,
                        )
                    mock_create.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
