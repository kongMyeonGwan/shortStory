"""Tests for Scene Purpose QA."""
import unittest

from app.models import Script, ScriptScene
from app.services.scene_purpose_qa import build_scene_purpose_report


def _script(n):
    return Script(title="t", character_sheet="", scenes=[ScriptScene(scene_number=i, narration=f"장면 {i}", image_prompt=f"prompt {i}") for i in range(1, n + 1)])


class TestScenePurposeQA(unittest.TestCase):
    def test_unique_scene_purposes_pass(self):
        bp = {"beats": [
            {"scene_role": "event", "event": "a", "narrative_purpose": "first", "emotional_purpose": "hope", "visual_anchor": "city"},
            {"scene_role": "emotion", "event": "b", "narrative_purpose": "second", "emotional_purpose": "sorrow", "visual_anchor": "room"},
        ]}
        report = build_scene_purpose_report(bp, _script(2))
        self.assertEqual(report["status"], "PASS")

    def test_repeated_purpose_signature_fails(self):
        bp = {"beats": [
            {"scene_role": "event", "event": "a", "narrative_purpose": "same", "emotional_purpose": "sad", "visual_anchor": "face"},
            {"scene_role": "event", "event": "a", "narrative_purpose": "same", "emotional_purpose": "sad", "visual_anchor": "face"},
        ]}
        report = build_scene_purpose_report(bp, _script(2))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("scene_purpose_repeated", {i["rule_id"] for i in report["issues"]})

    def test_scene_with_no_new_purpose_fails(self):
        bp = {"beats": [{}, {}]}
        report = build_scene_purpose_report(bp, _script(2))
        self.assertIn("scene_purpose_missing_new_information", {i["rule_id"] for i in report["issues"]})

    def test_emotion_only_scene_passes_when_emotion_is_new(self):
        bp = {"beats": [
            {"scene_role": "emotion", "event": "", "narrative_purpose": "feel", "emotional_purpose": "wonder", "visual_anchor": "silent sky"},
        ]}
        report = build_scene_purpose_report(bp, _script(1))
        self.assertEqual(report["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
