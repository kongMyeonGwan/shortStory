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
