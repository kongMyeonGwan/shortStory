import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app.config import settings
from app.models import ScriptScene
from app.services.character_consistency_qa import evaluate_happy_prince_character_observation, qa_character_consistency_with_vision


class TestCharacterConsistencyQA(unittest.TestCase):
    def test_passes_canonical_happy_prince_observation(self):
        issues = evaluate_happy_prince_character_observation({
            "prince_identity_consistent": True,
            "prince_statue_form_consistent": True,
            "prince_rendered_as_living_human": False,
            "swallow_identity_consistent": True,
            "swallow_blue_feathers": True,
            "swallow_white_chest": True,
            "swallow_not_statue": True,
            "swallow_rendered_as_metallic": False,
            "swallow_body_type_consistent": True,
            "confidence": 0.92,
            "reason": "same statue and small blue swallow",
        }, scene_number=3)

        self.assertEqual(issues, [])

    def test_fails_when_swallow_is_statue_or_metallic(self):
        issues = evaluate_happy_prince_character_observation({
            "prince_identity_consistent": True,
            "prince_statue_form_consistent": True,
            "prince_rendered_as_living_human": False,
            "swallow_identity_consistent": True,
            "swallow_blue_feathers": True,
            "swallow_white_chest": True,
            "swallow_not_statue": False,
            "swallow_rendered_as_metallic": True,
            "swallow_body_type_consistent": True,
            "confidence": 0.9,
            "reason": "bird appears golden metal",
        }, scene_number=4)

        rule_ids = {issue["rule_id"] for issue in issues}
        self.assertIn("swallow_not_statue", rule_ids)
        self.assertIn("swallow_rendered_as_metallic", rule_ids)

    def test_fails_when_prince_becomes_living_human(self):
        issues = evaluate_happy_prince_character_observation({
            "prince_identity_consistent": False,
            "prince_statue_form_consistent": False,
            "prince_rendered_as_living_human": True,
            "swallow_identity_consistent": True,
            "swallow_blue_feathers": True,
            "swallow_white_chest": True,
            "swallow_not_statue": True,
            "swallow_rendered_as_metallic": False,
            "swallow_body_type_consistent": True,
            "confidence": 0.85,
            "reason": "prince appears as a human boy",
        }, scene_number=5)

        rule_ids = {issue["rule_id"] for issue in issues}
        self.assertIn("prince_identity_consistent", rule_ids)
        self.assertIn("prince_statue_form_consistent", rule_ids)
        self.assertIn("prince_rendered_as_living_human", rule_ids)
    def test_fails_when_reference_similarity_is_low_or_drifted(self):
        issues = evaluate_happy_prince_character_observation({
            "prince_identity_consistent": True,
            "prince_statue_form_consistent": True,
            "prince_rendered_as_living_human": False,
            "swallow_identity_consistent": True,
            "swallow_blue_feathers": True,
            "swallow_white_chest": True,
            "swallow_not_statue": True,
            "swallow_rendered_as_metallic": False,
            "swallow_body_type_consistent": True,
            "compared_to_reference": True,
            "reference_prince_similarity_score": 0.4,
            "reference_swallow_similarity_score": 0.45,
            "prince_face_or_statue_shape_drift": True,
            "swallow_color_drift": True,
            "swallow_body_shape_drift": True,
            "confidence": 0.88,
            "reason": "current image does not match reference",
        }, scene_number=6)

        rule_ids = {issue["rule_id"] for issue in issues}
        self.assertIn("reference_prince_similarity_low", rule_ids)
        self.assertIn("reference_swallow_similarity_low", rule_ids)
        self.assertIn("prince_reference_shape_drift", rule_ids)
        self.assertIn("swallow_reference_color_drift", rule_ids)
        self.assertIn("swallow_reference_body_shape_drift", rule_ids)


class TestCharacterConsistencyVisionRouting(unittest.IsolatedAsyncioTestCase):
    def _image_path(self, tmp: str) -> Path:
        path = Path(tmp) / "scene_01.png"
        path.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="))
        return path

    async def test_character_consistency_uses_thinking_model(self):
        response = Mock()
        response.choices = [Mock(message=Mock(content=(
            '{"prince_identity_consistent":true,"prince_statue_form_consistent":true,'
            '"prince_rendered_as_living_human":false,"swallow_identity_consistent":true,'
            '"swallow_blue_feathers":true,"swallow_white_chest":true,"swallow_not_statue":true,'
            '"swallow_rendered_as_metallic":false,"swallow_body_type_consistent":true,'
            '"compared_to_reference":false,"reference_prince_similarity_score":0.9,'
            '"reference_swallow_similarity_score":0.9,"prince_face_or_statue_shape_drift":false,'
            '"swallow_color_drift":false,"swallow_body_shape_drift":false,'
            '"confidence":0.92,"reason":"same characters"}'
        )))]
        mock_create = AsyncMock(return_value=response)
        scene = ScriptScene(scene_number=1, narration="", image_prompt="")

        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.character_consistency_qa.client.chat.completions.create", new=mock_create):
                report = await qa_character_consistency_with_vision(scene, self._image_path(tmp))

        self.assertEqual(mock_create.await_args.kwargs["model"], settings.thinking_model)
        self.assertEqual(report["model_used"], settings.thinking_model)
        self.assertEqual(report["llm_route"], "thinking")
        self.assertEqual(report["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
