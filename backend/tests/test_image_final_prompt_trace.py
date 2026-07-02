import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app.models import ScriptScene
from app.services.image_generator import _write_final_image_prompt_trace, generate_single_image


class TestImageFinalPromptTrace(unittest.IsolatedAsyncioTestCase):
    def test_writes_scene_final_prompt_next_to_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "images" / "scene_01.png"
            output_path.parent.mkdir(parents=True)

            _write_final_image_prompt_trace(output_path, "final model prompt")

            trace_path = output_path.parent / "scene_01_final_prompt.txt"
            self.assertEqual(trace_path.read_text(encoding="utf-8"), "final model prompt")

    async def test_generate_single_image_injects_continuity_prompt_into_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "images" / "scene_02.png"
            output_path.parent.mkdir(parents=True)
            scene = ScriptScene(
                scene_number=2,
                narration="왕자는 루비를 나눠주었습니다",
                image_prompt="The Happy Prince statue has a ruby on his sword while overlooking the city",
            )
            response = Mock()
            response.data = [Mock(b64_json=base64.b64encode(b"fake-image").decode("ascii"))]

            with patch("app.services.image_generator.client.images.generate", new=AsyncMock(return_value=response)):
                await generate_single_image(
                    scene,
                    output_path,
                    character_sheet="The Happy Prince has a ruby on hilt and sapphire eyes; swallow is a living bird",
                    visual_style="pixar",
                    continuity_prompt="CURRENT SCENE STATE: scene_02 ruby=false left_sapphire=true right_sapphire=true gold_leaf=100 lead_exposed=false. The prince statue has NO ruby; the ruby must not reappear.",
                    scene_state={"scene_number": 2, "ruby": False, "left_sapphire": True, "right_sapphire": True, "gold_leaf": 100, "lead_exposed": False},
                )

            trace_text = output_path.with_name("scene_02_final_prompt.txt").read_text(encoding="utf-8")
            self.assertIn("Strict story continuity constraints", trace_text)
            self.assertIn("CURRENT SCENE STATE: scene_02", trace_text)
            self.assertIn("ruby=false", trace_text)
            self.assertIn("NO ruby", trace_text)
            self.assertIn("ruby must not reappear", trace_text)
            self.assertIn("ruby_attached=false", trace_text)
            self.assertNotIn("ruby on his sword", trace_text.lower())
            self.assertNotIn("ruby on hilt", trace_text.lower())


if __name__ == "__main__":
    unittest.main()
