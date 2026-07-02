import unittest

from app.models import Script, ScriptScene
from app.services.callback_qa import build_callback_qa_report
from app.services.story_continuity import build_callback_timeline_artifact, build_story_state_trace


class TestCallbackQA(unittest.TestCase):
    def _script(self, scenes):
        return Script(title="행복한 왕자", character_sheet="Happy Prince and swallow", scenes=scenes)

    def test_unresolved_swallow_commitment_fails(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
        ])
        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_callback_qa_report(script, trace)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("callback_resolution_failed_swallow_commitment", {issue["rule_id"] for issue in report["callback_issues"]})

    def test_swallow_commitment_resolved_by_death_passes(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
            ScriptScene(scene_number=2, narration="제비는 죽고 말았습니다", image_prompt="dead swallow [VISUAL_STATE: swallow died]"),
        ])
        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_callback_qa_report(script, trace)
        timeline = build_callback_timeline_artifact(trace)
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(timeline["scene_02"]["callback_state"]["swallow_will_not_leave"]["resolved"])


if __name__ == "__main__":
    unittest.main()
