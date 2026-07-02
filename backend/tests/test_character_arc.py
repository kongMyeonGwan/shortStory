import unittest

from app.models import Script, ScriptScene
from app.services.final_story_qa import build_final_story_qa_report
from app.services.story_continuity import build_character_arc_timeline_artifact, build_story_state_trace


class TestCharacterArc(unittest.TestCase):
    def _script(self, scenes):
        return Script(title="행복한 왕자", character_sheet="Happy Prince and swallow", scenes=scenes)

    def test_character_arc_progresses(self):
        trace = build_story_state_trace(self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
            ScriptScene(scene_number=3, narration="제비는 죽고 말았습니다", image_prompt="dead swallow [VISUAL_STATE: swallow died]"),
            ScriptScene(scene_number=4, narration="하늘의 천사가 왕자와 제비의 영혼을 천국으로 데려갔습니다", image_prompt="heavenly resolution [VISUAL_STATE: heaven and angels]"),
        ]), topic="행복한 왕자")
        arc = trace["final_state"]["character_arc_state"]
        self.assertIn("sacrificial", arc["prince_arc"])
        self.assertIn("redeemed", arc["prince_arc"])
        self.assertIn("devoted", arc["swallow_arc"])
        self.assertIn("dead", arc["swallow_arc"])
        self.assertIn("redeemed", arc["swallow_arc"])
        self.assertIn("character_arc_state", build_character_arc_timeline_artifact(trace)["scene_04"])

    def test_final_story_arc_qa_fails_when_incomplete(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])
        report = build_final_story_qa_report(script, build_story_state_trace(script, topic="행복한 왕자"))
        self.assertIn("arc_qa_failed_prince", {issue["rule_id"] for issue in report["arc_issues"]})
        self.assertIn("arc_qa_failed_swallow", {issue["rule_id"] for issue in report["arc_issues"]})


if __name__ == "__main__":
    unittest.main()
