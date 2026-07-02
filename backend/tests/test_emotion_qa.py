import unittest

from app.models import Script, ScriptScene
from app.services.emotion_qa import build_emotion_qa_report
from app.services.story_continuity import build_emotion_state_timeline_artifact, build_story_state_trace


class TestEmotionQA(unittest.TestCase):
    def _script(self, scenes):
        return Script(title="행복한 왕자", character_sheet="Happy Prince and swallow", scenes=scenes)

    def test_complete_emotion_flow_passes(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 죽고 말았습니다", image_prompt="dead swallow [VISUAL_STATE: swallow died]"),
            ScriptScene(scene_number=3, narration="하늘의 천사가 왕자와 제비의 영혼을 천국으로 데려갔습니다", image_prompt="heavenly resolution [VISUAL_STATE: heaven and angels]"),
        ])
        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_emotion_qa_report(script, trace)
        timeline = build_emotion_state_timeline_artifact(trace)
        self.assertEqual(report["status"], "PASS")
        self.assertIn("emotion_state", timeline["scene_03"])

    def test_incomplete_swallow_emotion_flow_fails(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])
        report = build_emotion_qa_report(script, build_story_state_trace(script, topic="행복한 왕자"))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("emotion_qa_failed_swallow_flow", {issue["rule_id"] for issue in report["emotion_issues"]})


if __name__ == "__main__":
    unittest.main()
