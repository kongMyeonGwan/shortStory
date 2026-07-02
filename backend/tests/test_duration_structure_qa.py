"""Comprehensive tests for Duration Structure QA."""
import unittest
from app.models import Script, ScriptScene
from app.services.duration_scaling_engine import build_story_blueprint
from app.services.duration_structure_qa import build_duration_structure_qa_report


def _make_script(n_scenes, title="행복한 왕자"):
    scenes = [ScriptScene(scene_number=i, narration=f"장면 {i} 고유 내용", image_prompt="prompt", duration_hint=6.0) for i in range(1, n_scenes + 1)]
    return Script(title=title, character_sheet="", scenes=scenes)


class TestSceneCountValidation(unittest.TestCase):
    def test_120s_with_too_few_scenes_fails(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        script = _make_script(10)
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("duration_scene_count_mismatch", {i["rule_id"] for i in report["issues"]})

    def test_60s_with_correct_count_passes(self):
        bp = build_story_blueprint(60, "행복한 왕자")
        script = _make_script(bp["target_scene_count"])
        report = build_duration_structure_qa_report(bp, script, {})
        mismatch = [i for i in report["issues"] if i["rule_id"] == "duration_scene_count_mismatch"]
        self.assertEqual(len(mismatch), 0)

    def test_120s_correct_count_no_mismatch(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        script = _make_script(bp["target_scene_count"])
        report = build_duration_structure_qa_report(bp, script, {})
        mismatch = [i for i in report["issues"] if i["rule_id"] == "duration_scene_count_mismatch"]
        self.assertEqual(len(mismatch), 0)


class TestSceneDurationBounds(unittest.TestCase):
    def test_too_short_scene_fails(self):
        bp = {"duration_seconds": 60, "target_scene_count": 1, "scene_duration_target": 6.0,
              "beats": [{"expected_duration_seconds": 6.0}], "qa_expectations": {"scene_duration_hard_min": 3.0, "scene_duration_hard_max": 9.0}}
        script = Script(title="x", character_sheet="", scenes=[ScriptScene(scene_number=1, narration="x", image_prompt="x", duration_hint=2.0)])
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertIn("scene_duration_too_short", {i["rule_id"] for i in report["issues"]})

    def test_too_long_scene_fails(self):
        bp = {"duration_seconds": 60, "target_scene_count": 1, "scene_duration_target": 6.0,
              "beats": [{"expected_duration_seconds": 6.0}], "qa_expectations": {"scene_duration_hard_min": 3.0, "scene_duration_hard_max": 9.0}}
        script = Script(title="x", character_sheet="", scenes=[ScriptScene(scene_number=1, narration="x", image_prompt="x", duration_hint=12.0)])
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertIn("scene_duration_too_long", {i["rule_id"] for i in report["issues"]})


class TestLongFormExpansion(unittest.TestCase):
    def test_120s_few_beat_types_fails(self):
        bp = {"duration_seconds": 120, "target_scene_count": 20, "scene_duration_target": 6.0,
              "beats": [{"beat_type": "setup", "event": f"e{i}"} for i in range(20)],
              "qa_expectations": {"min_distinct_beat_types": 5, "min_distinct_events": 12}}
        script = _make_script(20)
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertEqual(report["status"], "FAIL")

    def test_120s_collapsed_count_fails(self):
        bp = {"duration_seconds": 120, "target_scene_count": 10, "scene_duration_target": 12.0,
              "beats": [{"beat_type": f"type{i}", "event": f"e{i}"} for i in range(10)],
              "qa_expectations": {"min_distinct_beat_types": 5, "min_distinct_events": 12}}
        script = _make_script(10)
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertEqual(report["status"], "FAIL")


class TestContentUniqueness(unittest.TestCase):
    def test_repetitive_120s_content_fails(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        n = bp["target_scene_count"]
        scenes = [ScriptScene(scene_number=i, narration="왕자는 슬펐습니다 매우 슬펐습니다", image_prompt="p", duration_hint=6.0) for i in range(1, n + 1)]
        script = Script(title="행복한 왕자", character_sheet="", scenes=scenes)
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("duration_content_too_repetitive", {i["rule_id"] for i in report["issues"]})


class TestEventOrder(unittest.TestCase):
    def test_broken_event_order_fails(self):
        bp = build_story_blueprint(60, "행복한 왕자")
        trace = {"scene_states": [
            {"scene_number": 1, "events": [{"type": "remove_gold_leaf"}]},
            {"scene_number": 2, "events": [{"type": "remove_ruby"}]},
        ]}
        script = _make_script(bp["target_scene_count"])
        report = build_duration_structure_qa_report(bp, script, trace)
        order_issues = [i for i in report["issues"] if i["rule_id"] == "duration_beat_order_broken"]
        self.assertTrue(len(order_issues) > 0)


class TestExpandedSceneContract(unittest.TestCase):
    def test_120s_act_distribution_passes(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        script = _make_script(bp["target_scene_count"])
        report = build_duration_structure_qa_report(bp, script, {})
        issues = {i["rule_id"] for i in report["issues"]}
        self.assertNotIn("duration_act_distribution_mismatch", issues)
        self.assertEqual(report["longform_checks"]["expected_act_distribution"], report["longform_checks"]["observed_act_distribution"])

    def test_bad_act_distribution_fails(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        for beat in bp["beats"]:
            beat["act"] = "middle"
        script = _make_script(bp["target_scene_count"])
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertIn("duration_act_distribution_mismatch", {i["rule_id"] for i in report["issues"]})

    def test_missing_parent_beat_id_fails(self):
        bp = build_story_blueprint(70, "행복한 왕자")
        bp["beats"][0].pop("parent_beat_id", None)
        script = _make_script(bp["target_scene_count"])
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertIn("duration_missing_parent_beat_id", {i["rule_id"] for i in report["issues"]})

    def test_missing_scene_role_fails(self):
        bp = build_story_blueprint(70, "행복한 왕자")
        bp["beats"][0].pop("scene_role", None)
        script = _make_script(bp["target_scene_count"])
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertIn("duration_missing_scene_role", {i["rule_id"] for i in report["issues"]})

    def test_invalid_parent_beat_id_fails(self):
        bp = build_story_blueprint(70, "행복한 왕자")
        bp["beats"][0]["parent_beat_id"] = "not_a_real_parent"
        script = _make_script(bp["target_scene_count"])
        report = build_duration_structure_qa_report(bp, script, {})
        self.assertIn("duration_invalid_parent_beat_id", {i["rule_id"] for i in report["issues"]})


if __name__ == "__main__":
    unittest.main()
