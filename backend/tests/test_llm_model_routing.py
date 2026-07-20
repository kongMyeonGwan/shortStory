import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.config import settings
from app.services.script_generator import analyze_topic_essence, generate_script, validate_script_semantics


class TestLLMModelRouting(unittest.IsolatedAsyncioTestCase):
    def _response(self, content: str):
        response = Mock()
        response.choices = [Mock(message=Mock(content=content))]
        return response

    async def test_validate_script_semantics_uses_formatting_model(self):
        scenes = [
            {"scene_number": idx, "narration": f"Scene {idx} has distinct story movement."}
            for idx in range(1, 7)
        ]
        mock_create = AsyncMock(return_value=self._response("PASS"))

        with patch("app.services.script_generator.client.chat.completions.create", new=mock_create):
            await validate_script_semantics(scenes, duration_seconds=60)

        self.assertEqual(mock_create.await_args.kwargs["model"], settings.formatting_model)

    async def test_analyze_topic_essence_uses_thinking_model(self):
        mock_create = AsyncMock(return_value=self._response("# 분석\n\n내용"))

        with patch("app.services.script_generator.client.chat.completions.create", new=mock_create):
            result = await analyze_topic_essence("행복한 왕자", language="ko")

        self.assertIn("분석", result)
        self.assertEqual(mock_create.await_args.kwargs["model"], settings.thinking_model)

    async def test_generate_script_uses_thinking_model(self):
        scene_payload = [
            {
                "scene_number": idx,
                "narration": f"Distinct scene {idx} moves the story forward with warm detail",
                "image_prompt": f"A clear single illustration for scene {idx}. [CHARACTERS_IN_SCENE: none] [VISUAL_STATE: scene {idx}]",
                "visual_tone": "neutral",
            }
            for idx in range(1, 6)
        ]
        payload = json.dumps({"title": "Routing Test", "character_sheet": "[NARRATOR]: neutral", "scenes": scene_payload})
        mock_create = AsyncMock(return_value=self._response(payload))

        with patch("app.services.script_generator.client.chat.completions.create", new=mock_create), \
             patch("app.services.script_generator.validate_narration_subjects"), \
             patch("app.services.script_generator.validate_opening_hook"), \
             patch("app.services.script_generator.validate_ending_lesson"), \
             patch("app.services.script_generator.validate_script_flow_and_repetition"), \
             patch("app.services.script_generator.validate_script_semantics", new=AsyncMock()), \
             patch("app.services.script_generator.validate_korean_word_order"), \
             patch("app.services.script_generator.validate_korean_readability_and_naturalness", new=AsyncMock()):
            script = await generate_script(
                topic="routing smoke",
                language="en",
                duration_seconds=10,  # low length gate; test asserts model routing
                max_retries=0,
                voice_speed_factor=1.0,
            )

        self.assertEqual(script.title, "Routing Test")
        self.assertEqual(mock_create.await_args.kwargs["model"], settings.thinking_model)


if __name__ == "__main__":
    unittest.main()
