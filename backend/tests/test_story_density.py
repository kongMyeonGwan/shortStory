"""Tests for Story Density QA."""
import unittest

from app.models import Script, ScriptScene
from app.services.duration_scaling_engine import build_story_blueprint
from app.services.story_density_qa import build_story_density_report
from app.services.story_planner_engine import build_story_plan


def _script(n):
    return Script(title="행복한 왕자", character_sheet="", scenes=[ScriptScene(scene_number=i, narration=f"장면 {i}", image_prompt=f"prompt {i}", duration_hint=6.0) for i in range(1, n + 1)])


class TestStoryDensityQA(unittest.TestCase):
    def test_120s_with_60s_information_fails_sparse(self):
        plan = build_story_plan(120, "행복한 왕자")
        bp = build_story_blueprint(60, "행복한 왕자")
        bp["duration_seconds"] = 120
        report = build_story_density_report(plan, bp, _script(len(bp["beats"])))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("story_density_too_sparse", {i["rule_id"] for i in report["issues"]})

    def test_60s_with_240s_information_fails_overpacked(self):
        plan = build_story_plan(60, "행복한 왕자")
        bp = build_story_blueprint(240, "행복한 왕자")
        bp["duration_seconds"] = 60
        report = build_story_density_report(plan, bp, _script(len(bp["beats"])))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("story_density_overpacked", {i["rule_id"] for i in report["issues"]})

    def test_120s_happy_prince_passes(self):
        plan = build_story_plan(120, "행복한 왕자")
        bp = build_story_blueprint(120, "행복한 왕자", story_plan=plan)
        report = build_story_density_report(plan, bp, _script(len(bp["beats"])))
        self.assertEqual(report["status"], "PASS")

    def test_scene_information_overload_fails(self):
        plan = build_story_plan(60, "행복한 왕자")
        bp = build_story_blueprint(60, "행복한 왕자", story_plan=plan)
        trace = {"scene_states": [{"scene_number": 1, "events": [{"type": "a"}, {"type": "b"}, {"type": "c"}, {"type": "d"}, {"type": "e"}]}]}
        report = build_story_density_report(plan, bp, _script(len(bp["beats"])), trace)
        self.assertIn("scene_information_overload", {i["rule_id"] for i in report["issues"]})


if __name__ == "__main__":
    unittest.main()
