import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app.config import settings
from app.models import ScriptScene
from app.services.image_generator import evaluate_happy_prince_vision_observation, qa_scene_image_with_vision


class TestImageVisionQA(unittest.IsolatedAsyncioTestCase):
    def _image_path(self, tmp: str) -> Path:
        path = Path(tmp) / "scene_01.png"
        path.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="))
        return path

    def _response(self, content: str):
        response = Mock()
        response.choices = [Mock(message=Mock(content=content))]
        return response

    def test_deterministic_ruby_mismatch_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"ruby": False},
            {"ruby_visible": True, "ruby_attached_to_prince": True},
        )

        self.assertIn("ruby_absent", {issue["rule_id"] for issue in issues})

    def test_deterministic_left_sapphire_mismatch_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"left_sapphire": False},
            {"left_sapphire_visible": True, "left_sapphire_attached_to_prince": True},
        )

        self.assertIn("left_sapphire_absent", {issue["rule_id"] for issue in issues})

    def test_deterministic_low_gold_mismatch_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"gold_leaf": 10},
            {"fully_golden_statue": True},
        )

        self.assertIn("gold_leaf_low_not_full_gold", {issue["rule_id"] for issue in issues})

    def test_deterministic_lead_exposed_mismatch_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"lead_exposed": True},
            {"lead_exposed_visible": False},
        )

        self.assertIn("lead_exposed_missing", {issue["rule_id"] for issue in issues})

    def test_deterministic_gold_percent_mismatch_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"gold_leaf": 70},
            {"gold_leaf_visible_percent": 95, "fully_golden_statue": False},
        )

        self.assertIn("gold_leaf_percent_mismatch", {issue["rule_id"] for issue in issues})

    def test_deterministic_gold_percent_within_tolerance_passes(self):
        issues = evaluate_happy_prince_vision_observation(
            {"gold_leaf": 70},
            {"gold_leaf_visible_percent": 72, "fully_golden_statue": False},
        )

        self.assertNotIn("gold_leaf_percent_mismatch", {issue["rule_id"] for issue in issues})

    def test_deterministic_beauty_level_mismatch_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"prince_beauty_level": 20},
            {"beauty_level_visible_score": 75},
        )

        self.assertIn("beauty_level_mismatch", {issue["rule_id"] for issue in issues})

    def test_transfer_missing_fails_on_removal_event(self):
        issues = evaluate_happy_prince_vision_observation(
            {"events": [{"type": "remove_ruby"}]},
            {"ruby_transfer_visible": False, "swallow_pecking_prince_face": False},
        )
        self.assertIn("ruby_transfer_missing", {issue["rule_id"] for issue in issues})

    def test_transfer_visible_passes_on_removal_event(self):
        issues = evaluate_happy_prince_vision_observation(
            {"events": [{"type": "remove_ruby"}]},
            {"ruby_transfer_visible": True, "swallow_pecking_prince_face": False},
        )
        self.assertNotIn("ruby_transfer_missing", {issue["rule_id"] for issue in issues})

    def test_sapphire_transfer_missing_fails_on_sapphire_removal_event(self):
        issues = evaluate_happy_prince_vision_observation(
            {"events": [{"type": "remove_left_sapphire"}]},
            {"sapphire_transfer_visible": False, "swallow_pecking_prince_face": False},
        )
        self.assertIn("sapphire_transfer_missing", {issue["rule_id"] for issue in issues})

    def test_swallow_pecking_prince_face_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"events": [{"type": "remove_ruby"}]},
            {"ruby_transfer_visible": True, "swallow_pecking_prince_face": True},
        )
        self.assertIn("swallow_pecking_prince_face", {issue["rule_id"] for issue in issues})

    def test_deep_relationship_appearing_unrelated_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"relationship_state": {"prince_swallow": {"trust_level": 90, "loyalty_level": 90, "bond": "devoted_friend", "swallow_committed_to_prince": True}}},
            {"prince_swallow_close_together": False, "swallow_appears_loyal": False, "emotional_bond_visible": False, "characters_appear_unrelated": True},
        )
        rule_ids = {issue["rule_id"] for issue in issues}
        self.assertIn("relationship_committed_not_close", rule_ids)
        self.assertIn("relationship_loyalty_not_visible", rule_ids)
        self.assertIn("relationship_bond_not_visible", rule_ids)
        self.assertIn("relationship_appears_unrelated", rule_ids)

    def test_helper_relationship_unrelated_fails(self):
        issues = evaluate_happy_prince_vision_observation(
            {"relationship_state": {"prince_swallow": {"trust_level": 50, "loyalty_level": 40, "bond": "helper"}}},
            {"characters_appear_unrelated": True},
        )
        self.assertIn("relationship_appears_unrelated", {issue["rule_id"] for issue in issues})

    async def test_vision_pass_response_passes(self):
        scene = ScriptScene(scene_number=1, narration="", image_prompt="")
        state = {"ruby": False, "left_sapphire": True, "right_sapphire": True, "gold_leaf": 100, "lead_exposed": False}
        content = '{"ruby_visible":false,"ruby_attached_to_prince":false,"left_sapphire_visible":true,"left_sapphire_attached_to_prince":true,"right_sapphire_visible":true,"right_sapphire_attached_to_prince":true,"fully_golden_statue":false,"lead_exposed_visible":false,"gold_leaf_visible_percent":100,"gold_leaf_on_prince_percent":100,"ruby_transfer_visible":false,"sapphire_transfer_visible":false,"swallow_pecking_prince_face":false,"beauty_level_visible_score":100,"prince_swallow_close_together":true,"swallow_appears_loyal":true,"emotional_bond_visible":true,"characters_appear_unrelated":false,"confidence":0.92,"reason":"ruby is not visible"}'
        mock_create = AsyncMock(return_value=self._response(content))
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.image_generator.client.chat.completions.create", new=mock_create):
                report = await qa_scene_image_with_vision(scene, self._image_path(tmp), state)

        self.assertEqual(mock_create.await_args.kwargs["model"], settings.thinking_model)
        self.assertEqual(report["model_used"], settings.thinking_model)
        self.assertEqual(report["llm_route"], "thinking")
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["input_type"], "actual_png_image")
        self.assertEqual(report["vision_input_mode"], "data_image_url_base64")
        self.assertTrue(report["prompt_used_only_as_context"])
        self.assertGreater(report["image_bytes"], 0)

    async def test_vision_observed_mismatch_fails_even_if_model_says_pass(self):
        scene = ScriptScene(scene_number=1, narration="", image_prompt="")
        state = {"ruby": False, "left_sapphire": True, "right_sapphire": True, "gold_leaf": 100, "lead_exposed": False}
        content = '{"ruby_visible":true,"ruby_attached_to_prince":true,"left_sapphire_visible":true,"left_sapphire_attached_to_prince":true,"right_sapphire_visible":true,"right_sapphire_attached_to_prince":true,"fully_golden_statue":false,"lead_exposed_visible":false,"gold_leaf_visible_percent":100,"gold_leaf_on_prince_percent":100,"ruby_transfer_visible":false,"sapphire_transfer_visible":false,"swallow_pecking_prince_face":false,"beauty_level_visible_score":100,"prince_swallow_close_together":true,"swallow_appears_loyal":true,"emotional_bond_visible":true,"characters_appear_unrelated":false,"confidence":0.91,"reason":"ruby visible"}'
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.image_generator.client.chat.completions.create", new=AsyncMock(return_value=self._response(content))):
                report = await qa_scene_image_with_vision(scene, self._image_path(tmp), state)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("ruby_absent", {issue["rule_id"] for issue in report["issues"]})

    async def test_missing_observed_state_keys_fails_closed(self):
        scene = ScriptScene(scene_number=1, narration="", image_prompt="")
        state = {"ruby": False, "left_sapphire": True, "right_sapphire": True, "gold_leaf": 100, "lead_exposed": False}
        content = '{"ruby_visible":false}'
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.image_generator.client.chat.completions.create", new=AsyncMock(return_value=self._response(content))):
                report = await qa_scene_image_with_vision(scene, self._image_path(tmp), state)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("vision_qa_error", {issue["rule_id"] for issue in report["issues"]})

    async def test_missing_keys_retries_and_then_passes(self):
        scene = ScriptScene(scene_number=1, narration="", image_prompt="")
        state = {"ruby": False, "left_sapphire": True, "right_sapphire": True, "gold_leaf": 100, "lead_exposed": False}
        bad = self._response('{"ruby_visible":false}')
        good = self._response('{"ruby_visible":false,"ruby_attached_to_prince":false,"left_sapphire_visible":true,"left_sapphire_attached_to_prince":true,"right_sapphire_visible":true,"right_sapphire_attached_to_prince":true,"fully_golden_statue":false,"lead_exposed_visible":false,"gold_leaf_visible_percent":100,"gold_leaf_on_prince_percent":100,"ruby_transfer_visible":false,"sapphire_transfer_visible":false,"swallow_pecking_prince_face":false,"beauty_level_visible_score":100,"prince_swallow_close_together":true,"swallow_appears_loyal":true,"emotional_bond_visible":true,"characters_appear_unrelated":false,"confidence":0.9,"reason":"complete"}')
        mock_create = AsyncMock(side_effect=[bad, good])
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.image_generator.client.chat.completions.create", new=mock_create):
                report = await qa_scene_image_with_vision(scene, self._image_path(tmp), state)

        self.assertEqual(report["status"], "PASS")
        self.assertEqual(mock_create.await_count, 2)

    async def test_malformed_json_fails_closed(self):
        scene = ScriptScene(scene_number=1, narration="", image_prompt="")
        state = {"ruby": False, "left_sapphire": True, "right_sapphire": True, "gold_leaf": 100, "lead_exposed": False}
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.image_generator.client.chat.completions.create", new=AsyncMock(return_value=self._response("not-json"))):
                report = await qa_scene_image_with_vision(scene, self._image_path(tmp), state)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("vision_qa_error", {issue["rule_id"] for issue in report["issues"]})


if __name__ == "__main__":
    unittest.main()
