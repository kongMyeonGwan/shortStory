import unittest

from app.models import Script, ScriptScene
from app.services.meaning_qa import build_meaning_qa_report
from app.services.story_continuity import build_scene_state_ledger, build_story_state_trace
from app.services.theme_drift_qa import build_theme_drift_qa_report


class TestMeaningQA(unittest.TestCase):
    def _script(self, scenes):
        return Script(title="행복한 왕자", character_sheet="Happy Prince and swallow", scenes=scenes)

    def _complete_script(self):
        return self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 루비를 가난한 집의 재봉사에게 전했습니다", image_prompt="ruby delivered [VISUAL_STATE: poor house with ruby]"),
            ScriptScene(scene_number=3, narration="왕자는 왼쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="left sapphire removed [VISUAL_STATE: left sapphire removed]"),
            ScriptScene(scene_number=4, narration="제비는 사파이어를 가난한 학생에게 전했습니다", image_prompt="student with sapphire [VISUAL_STATE: student with sapphire]"),
            ScriptScene(scene_number=5, narration="왕자는 오른쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="right sapphire removed [VISUAL_STATE: right sapphire removed]"),
            ScriptScene(scene_number=6, narration="제비는 사파이어를 성냥팔이 소녀에게 전했습니다", image_prompt="match girl with sapphire [VISUAL_STATE: match girl with sapphire]"),
            ScriptScene(scene_number=7, narration="황금 조각을 떼어 가난한 사람들에게 나누었습니다", image_prompt="gold leaf removed [VISUAL_STATE: gold leaf removed for poor people]"),
            ScriptScene(scene_number=8, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
            ScriptScene(scene_number=9, narration="제비는 죽고 납 심장만 남았습니다", image_prompt="dead swallow and lead heart [VISUAL_STATE: swallow died, lead heart remained]"),
            ScriptScene(scene_number=10, narration="하늘의 천사가 왕자와 제비의 영혼을 천국으로 데려갔습니다", image_prompt="heavenly resolution [VISUAL_STATE: heaven and angels]"),
        ])

    def test_meaning_qa_passes_complete_happy_prince(self):
        script = self._complete_script()
        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_meaning_qa_report(script, trace, build_theme_drift_qa_report(script, build_scene_state_ledger(trace)))
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["meaning_issues"], [])

    def test_meaning_qa_fails_incomplete_story(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])
        report = build_meaning_qa_report(script, build_story_state_trace(script, topic="행복한 왕자"))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("meaning_qa_failed", {issue["rule_id"] for issue in report["meaning_issues"]})


if __name__ == "__main__":
    unittest.main()
