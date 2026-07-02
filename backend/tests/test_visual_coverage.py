"""Tests for Visual Coverage QA and Scene Diversity QA."""
import unittest

from app.models import Script, ScriptScene
from app.services.scene_diversity_qa import build_scene_diversity_report
from app.services.visual_coverage_qa import build_visual_coverage_report


def _script(n):
    return Script(title="t", character_sheet="", scenes=[ScriptScene(scene_number=i, narration=f"n {i}", image_prompt=f"p {i}") for i in range(1, n + 1)])


def _vision(states):
    return {"results": [{"scene_number": i + 1, "observed_state": state} for i, state in enumerate(states)]}


class TestVisualCoverageQA(unittest.TestCase):
    def test_prince_face_dominates_fails(self):
        states = [{"dominant_character_observed": "prince", "camera_direction_observed": "close_up"} for _ in range(15)]
        report = build_visual_coverage_report(_script(15), {"beats": []}, _vision(states))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("character_visual_overconcentration", {i["rule_id"] for i in report["issues"]})

    def test_required_object_never_observed_fails(self):
        bp = {"beats": [{"required_objects": ["ruby"]}]}
        report = build_visual_coverage_report(_script(1), bp, _vision([{"important_objects": {}}]))
        self.assertIn("required_object_visual_coverage_missing", {i["rule_id"] for i in report["issues"]})

    def test_varied_visuals_pass(self):
        states = [
            {"dominant_character_observed": "prince", "camera_direction_observed": "wide", "location_observed": "square", "color_grading_observed": "gold", "important_objects": {"ruby": {"visible": True}}},
            {"dominant_character_observed": "swallow", "camera_direction_observed": "close_up", "location_observed": "room", "color_grading_observed": "blue", "important_objects": {"ruby": {"visible": True}}},
            {"dominant_character_observed": "child", "camera_direction_observed": "medium", "location_observed": "street", "color_grading_observed": "warm", "important_objects": {"ruby": {"visible": True}}},
        ]
        report = build_visual_coverage_report(_script(3), {"beats": [{"required_objects": ["ruby"]}]}, _vision(states))
        self.assertEqual(report["status"], "PASS")


class TestSceneDiversityQA(unittest.TestCase):
    def test_wide_wide_wide_fails(self):
        states = [{"camera_direction_observed": "wide"}, {"camera_direction_observed": "wide"}, {"camera_direction_observed": "wide"}]
        report = build_scene_diversity_report(_script(3), {"beats": [{}, {}, {}]}, _vision(states))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("camera_repetition_window", {i["rule_id"] for i in report["issues"]})


if __name__ == "__main__":
    unittest.main()
