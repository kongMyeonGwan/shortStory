import unittest

from app.models import Script, ScriptScene
from app.services.final_story_qa import build_final_story_qa_report
from app.services.story_continuity import build_story_state_trace


class TestFinalStoryQA(unittest.TestCase):
    def _script(self, scenes):
        return Script(
            title="행복한 왕자",
            character_sheet="Happy Prince statue and a blue swallow with white chest",
            scenes=scenes,
        )

    def test_missing_original_events_fails(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="행복한 왕자는 도시를 바라보았습니다", image_prompt="gold statue and swallow"),
        ])

        report = build_final_story_qa_report(script, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("remove_ruby", report["missing_events"])
        self.assertIn("two_sapphire_removals", report["missing_events"])

    def test_image_and_character_qa_failures_are_propagated(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed"),
        ])
        trace = build_story_state_trace(script, topic="행복한 왕자")

        report = build_final_story_qa_report(
            script,
            trace,
            image_vision_report={"status": "FAIL", "issues": [{"rule_id": "ruby_absent"}]},
            character_consistency_report={"status": "FAIL", "issues": [{"rule_id": "swallow_not_statue"}]},
            story_continuity_report={"status": "PASS", "issues": []},
            state_drift_report={"status": "FAIL", "issues": [{"rule_id": "state_drift_ruby_reappeared"}]},
            object_lifetime_qa_report={"status": "FAIL", "issues": [{"rule_id": "object_restored_without_event"}]},
            scene_transition_qa_report={"status": "FAIL", "issues": [{"rule_id": "time_continuity_broken"}]},
            theme_drift_report={"status": "FAIL", "issues": [{"rule_id": "theme_drift_sacrifice"}]},
            meaning_qa_report={"status": "FAIL", "meaning_issues": [{"rule_id": "meaning_qa_failed"}]},
            director_composition_qa_report={"status": "FAIL", "issues": [{"rule_id": "transfer_action_unclear"}]},
            visual_style_drift_report={"status": "FAIL", "issues": [{"rule_id": "style_drift_detected"}]},
            score_report={"status": "FAIL", "issues": [{"rule_id": "cinematic_scene_score_too_low"}]},
            shot_plan_report={"status": "FAIL", "issues": [{"rule_id": "shot_plan_mismatch"}]},
            emotion_curve_report={"status": "FAIL", "issues": [{"rule_id": "emotion_curve_jump"}]},
            narrative_pacing_report={"status": "FAIL", "issues": [{"rule_id": "narrative_pacing_repetition"}]},
            visual_memory_report={"status": "FAIL", "issues": [{"rule_id": "visual_memory_style_drift_failed"}]},
            director_report={"status": "FAIL", "issues": [{"rule_id": "director_report_linked_score_failed"}]},
        )

        rule_ids = {issue["rule_id"] for issue in report["issues"]}
        self.assertIn("image_vision_qa_failed", rule_ids)
        self.assertIn("character_consistency_qa_failed", rule_ids)
        self.assertIn("state_drift_qa_failed", rule_ids)
        self.assertIn("object_lifetime_qa_failed", rule_ids)
        self.assertIn("scene_transition_qa_failed", rule_ids)
        self.assertIn("theme_drift_qa_failed", rule_ids)
        self.assertIn("meaning_qa_failed", rule_ids)
        self.assertIn("director_composition_qa_failed", rule_ids)
        self.assertIn("visual_style_drift_qa_failed", rule_ids)
        self.assertIn("cinematic_score_failed", rule_ids)
        self.assertIn("shot_plan_failed", rule_ids)
        self.assertIn("emotion_curve_failed", rule_ids)
        self.assertIn("narrative_pacing_failed", rule_ids)
        self.assertIn("visual_memory_failed", rule_ids)
        self.assertIn("director_report_failed", rule_ids)
        self.assertEqual(report["linked_reports"]["image_vision_qa_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["state_drift_qa_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["object_lifetime_qa_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["scene_transition_qa_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["theme_drift_qa_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["meaning_qa_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["director_composition_qa_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["visual_style_drift_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["cinematic_score_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["shot_plan_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["emotion_curve_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["narrative_pacing_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["visual_memory_status"], "FAIL")
        self.assertEqual(report["linked_reports"]["director_report_status"], "FAIL")

    def test_original_event_order_failure(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="황금 조각을 떼어 가난한 사람들에게 나누었습니다", image_prompt="gold leaf removed"),
            ScriptScene(scene_number=2, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed"),
        ])

        report = build_final_story_qa_report(script, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("remove_ruby_before_remove_gold_leaf", {issue["rule_id"] for issue in report["issues"]})

    def test_missing_callback_payoff_fails(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="도시는 조용했습니다", image_prompt="quiet city [VISUAL_STATE: no ruby remains]"),
        ])

        report = build_final_story_qa_report(script, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("callback_ruby_removed_paid_off", {issue["rule_id"] for issue in report["callback_issues"]})
        self.assertIn("consequence_ruby_charity_unresolved", {issue["rule_id"] for issue in report["consequence_issues"]})
        self.assertIn("theme_qa_failed_sacrifice", {issue["rule_id"] for issue in report["theme_issues"]})
        self.assertIn("callback_checks", report)
        self.assertIn("consequence_checks", report)
        self.assertIn("theme_checks", report)

    def test_callback_payoffs_are_recorded_when_delivered_and_resolved(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 루비를 가난한 집의 재봉사에게 전했습니다", image_prompt="ruby delivered [VISUAL_STATE: poor house with ruby]"),
            ScriptScene(scene_number=3, narration="왕자는 왼쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="sapphire removed [VISUAL_STATE: left sapphire removed]"),
            ScriptScene(scene_number=4, narration="제비는 사파이어를 가난한 학생에게 전했습니다", image_prompt="student with sapphire [VISUAL_STATE: student with sapphire]"),
            ScriptScene(scene_number=5, narration="왕자는 오른쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="sapphire removed [VISUAL_STATE: right sapphire removed]"),
            ScriptScene(scene_number=6, narration="제비는 사파이어를 성냥팔이 소녀에게 전했습니다", image_prompt="match girl with sapphire [VISUAL_STATE: match girl with sapphire]"),
            ScriptScene(scene_number=7, narration="황금 조각을 떼어 가난한 사람들에게 나누었습니다", image_prompt="gold leaf removed [VISUAL_STATE: gold leaf removed for poor people]"),
            ScriptScene(scene_number=8, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
            ScriptScene(scene_number=9, narration="제비는 죽고 납 심장만 남았습니다", image_prompt="dead swallow and lead heart [VISUAL_STATE: swallow died, lead heart remained]"),
            ScriptScene(scene_number=10, narration="하늘의 천사가 왕자와 제비의 영혼을 천국으로 데려갔습니다", image_prompt="heavenly resolution [VISUAL_STATE: heaven and angels]"),
        ])

        report = build_final_story_qa_report(script, build_story_state_trace(script, topic="행복한 왕자"))

        callback_status = {check["rule_id"]: check["status"] for check in report["callback_checks"]}
        consequence_status = {check["rule_id"]: check["status"] for check in report["consequence_checks"]}
        theme_status = {check["rule_id"]: check["status"] for check in report["theme_checks"]}
        self.assertEqual(callback_status["callback_ruby_removed_paid_off"], "PASS")
        self.assertEqual(callback_status["callback_swallow_death_resolved"], "PASS")
        self.assertEqual(consequence_status["consequence_ruby_charity_resolved"], "PASS")
        self.assertEqual(consequence_status["consequence_left_sapphire_charity_resolved"], "PASS")
        self.assertEqual(consequence_status["consequence_right_sapphire_charity_resolved"], "PASS")
        self.assertEqual(consequence_status["consequence_gold_leaf_charity_resolved"], "PASS")
        self.assertEqual(theme_status["theme_sacrifice_threshold"], "PASS")
        self.assertEqual(theme_status["theme_compassion_threshold"], "PASS")
        self.assertEqual(theme_status["theme_charity_threshold"], "PASS")
        self.assertEqual(theme_status["theme_love_threshold"], "PASS")
        self.assertEqual(theme_status["theme_redemption_threshold"], "PASS")
        self.assertEqual(report["consequence_issues"], [])
        self.assertEqual(report["theme_issues"], [])


if __name__ == "__main__":
    unittest.main()
