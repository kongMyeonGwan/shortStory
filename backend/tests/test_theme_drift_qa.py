import unittest

from app.models import Script, ScriptScene
from app.services.story_continuity import build_scene_state_ledger, build_story_state_trace
from app.services.theme_drift_qa import build_theme_drift_qa_report, evaluate_scene_theme_drift


class TestThemeDriftQA(unittest.TestCase):
    def test_sacrifice_drift_fails_on_greedy_scene(self):
        issues = evaluate_scene_theme_drift(
            {"theme_state": {"sacrifice": 3}},
            "The scene becomes selfish, greedy, and full of luxury.",
            6,
        )
        self.assertIn("theme_drift_sacrifice", {issue["rule_id"] for issue in issues})

    def test_report_fails_after_established_theme_drifts(self):
        script = Script(
            title="행복한 왕자",
            character_sheet="Happy Prince and swallow",
            scenes=[
                ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
                ScriptScene(scene_number=2, narration="왕자는 왼쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="left sapphire removed [VISUAL_STATE: left sapphire removed]"),
                ScriptScene(scene_number=3, narration="왕자는 오른쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="right sapphire removed [VISUAL_STATE: right sapphire removed]"),
                ScriptScene(scene_number=4, narration="갑자기 사치와 탐욕으로 가득한 장면이 되었습니다", image_prompt="luxury and greedy city"),
            ],
        )
        ledger = build_scene_state_ledger(build_story_state_trace(script, topic="행복한 왕자"))
        report = build_theme_drift_qa_report(script, ledger)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("theme_drift_sacrifice", {issue["rule_id"] for issue in report["issues"]})


if __name__ == "__main__":
    unittest.main()
