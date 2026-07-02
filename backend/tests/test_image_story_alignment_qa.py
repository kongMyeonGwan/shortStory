"""Comprehensive tests for Image-Story Alignment QA."""
import unittest
from app.models import Script, ScriptScene
from app.services.image_story_alignment_qa import build_image_story_alignment_report


class TestRubyTransfer(unittest.TestCase):
    def test_ruby_not_visualized_fails(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="제비가 루비를 전달했습니다", image_prompt="ruby delivery [VISUAL_STATE: ruby delivered]")])
        bp = {"beats": [{"event": "deliver_ruby", "visual_goal": "swallow delivering ruby"}]}
        vision = {"results": [{"scene_number": 1, "observed_state": {"important_objects": {"ruby": {"visible": False}}, "ruby_visible": False}}]}
        report = build_image_story_alignment_report(script, bp, vision)
        self.assertEqual(report["status"], "FAIL")

    def test_ruby_visualized_passes(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="제비가 루비를 전달했습니다", image_prompt="swallow delivering ruby [VISUAL_STATE: ruby delivered]")])
        bp = {"beats": [{"event": "deliver_ruby", "visual_goal": "swallow delivering ruby"}]}
        vision = {"results": [{"scene_number": 1, "observed_state": {"important_objects": {"ruby": {"visible": True}}, "ruby_visible": True}}]}
        report = build_image_story_alignment_report(script, bp, vision)
        self.assertEqual(report["status"], "PASS")


class TestNarrationMismatch(unittest.TestCase):
    def test_narration_missing_event_keywords_fails(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="왕자가 광장에 서있었습니다", image_prompt="prince in square gold statue")])
        bp = {"beats": [{"event": "remove_ruby", "visual_goal": "close-up ruby removal"}]}
        report = build_image_story_alignment_report(script, bp)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("narration_prompt_event_mismatch", {i["rule_id"] for i in report["issues"]})

    def test_prompt_missing_event_keywords_fails(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="루비를 제비에게 주었습니다", image_prompt="beautiful sunset cityscape")])
        bp = {"beats": [{"event": "remove_ruby", "visual_goal": "close-up ruby removal"}]}
        report = build_image_story_alignment_report(script, bp)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("prompt_blueprint_event_mismatch", {i["rule_id"] for i in report["issues"]})


class TestVisualGoal(unittest.TestCase):
    def test_missing_visual_goal_fails(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="제비가 날아갔습니다", image_prompt="empty landscape")])
        bp = {"beats": [{"event": "swallow_arrives", "visual_goal": "swallow flying into city"}]}
        report = build_image_story_alignment_report(script, bp)
        issues = {i["rule_id"] for i in report["issues"]}
        self.assertIn("scene_visual_goal_missing", issues)


class TestExpansionBeatEvents(unittest.TestCase):
    def test_expansion_event_checked(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="극작가가 추위에 떨고 있었습니다 촛불이 꺼져가고", image_prompt="cold attic with playwright candle")])
        bp = {"beats": [{"event": "playwright_cold_detail", "visual_goal": "cold attic with dim candlelight"}]}
        report = build_image_story_alignment_report(script, bp)
        self.assertEqual(report["status"], "PASS")


class TestMultiSceneAlignment(unittest.TestCase):
    def test_20_scene_varied_passes(self):
        scenes = []
        beats = []
        for i in range(1, 21):
            scenes.append(ScriptScene(scene_number=i, narration=f"고유한 장면 {i}", image_prompt=f"unique scene {i} visual"))
            beats.append({"event": f"generic_event_{i}", "visual_goal": f"visual {i}"})
        script = Script(title="test", character_sheet="", scenes=scenes)
        bp = {"beats": beats}
        report = build_image_story_alignment_report(script, bp)
        self.assertEqual(report["status"], "PASS")


class TestMandatoryVisualElements(unittest.TestCase):
    def test_mandatory_visual_elements_pass_when_in_narration_and_prompt(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="제비가 루비를 조용히 품었습니다", image_prompt="swallow carrying ruby above city")])
        bp = {"beats": [{"event": "generic_event", "visual_goal": "swallow delivering ruby", "mandatory_visual_elements": ["ruby"], "parent_beat_id": "deliver_ruby"}]}
        report = build_image_story_alignment_report(script, bp)
        self.assertEqual(report["status"], "PASS")

    def test_mandatory_visual_element_missing_from_narration_fails(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="제비가 밤하늘을 날았습니다", image_prompt="swallow carrying ruby above city")])
        bp = {"beats": [{"event": "generic_event", "visual_goal": "ruby delivery", "mandatory_visual_elements": ["ruby"], "parent_beat_id": "deliver_ruby"}]}
        report = build_image_story_alignment_report(script, bp)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("mandatory_visual_element_missing_from_narration", {i["rule_id"] for i in report["issues"]})
        self.assertEqual(report["issues"][0]["parent_beat_id"], "deliver_ruby")

    def test_mandatory_visual_element_missing_from_prompt_fails(self):
        script = Script(title="행복한 왕자", character_sheet="", scenes=[
            ScriptScene(scene_number=1, narration="제비가 루비를 들고 날았습니다", image_prompt="swallow above a moonlit city")])
        bp = {"beats": [{"event": "generic_event", "visual_goal": "ruby delivery", "mandatory_visual_elements": ["ruby"], "parent_beat_id": "deliver_ruby"}]}
        report = build_image_story_alignment_report(script, bp)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("mandatory_visual_element_missing_from_prompt", {i["rule_id"] for i in report["issues"]})


class TestReportStructure(unittest.TestCase):
    def test_report_has_summary(self):
        script = Script(title="t", character_sheet="", scenes=[ScriptScene(scene_number=1, narration="x", image_prompt="y")])
        bp = {"beats": [{"event": "generic", "visual_goal": "vg"}]}
        report = build_image_story_alignment_report(script, bp)
        self.assertIn("summary", report)
        self.assertIn("total_scenes", report["summary"])
        self.assertIn("warnings", report)


if __name__ == "__main__":
    unittest.main()
