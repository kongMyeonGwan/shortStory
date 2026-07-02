import unittest

from app.services.state_drift_qa import build_state_drift_qa_report, evaluate_scene_state_drift


class TestStateDriftQA(unittest.TestCase):
    def test_removed_ruby_carried_elsewhere_passes_but_attached_to_prince_fails(self):
        allowed = evaluate_scene_state_drift({"ruby": False}, {"ruby_visible": True, "ruby_attached_to_prince": False}, 2)
        self.assertEqual(allowed, [])
        issues = evaluate_scene_state_drift({"ruby": False}, {"ruby_visible": True, "ruby_attached_to_prince": True}, 2)
        self.assertIn("state_drift_ruby_restored_to_prince", {issue["rule_id"] for issue in issues})

    def test_removed_sapphires_visible_fail(self):
        issues = evaluate_scene_state_drift(
            {"left_sapphire": False, "right_sapphire": False},
            {"left_sapphire_visible": True, "left_sapphire_attached_to_prince": True, "right_sapphire_visible": True, "right_sapphire_attached_to_prince": True},
            4,
        )
        rule_ids = {issue["rule_id"] for issue in issues}
        self.assertIn("state_drift_left_sapphire_restored_to_prince", rule_ids)
        self.assertIn("state_drift_right_sapphire_restored_to_prince", rule_ids)

    def test_low_gold_fully_golden_fails(self):
        issues = evaluate_scene_state_drift(
            {"gold_leaf": 20},
            {"fully_golden_statue": True, "gold_leaf_visible_percent": 95, "gold_leaf_on_prince_percent": 95},
            8,
        )
        rule_ids = {issue["rule_id"] for issue in issues}
        self.assertIn("state_drift_gold_restored_full", rule_ids)
        self.assertIn("state_drift_gold_leaf_restored_on_prince", rule_ids)

    def test_low_beauty_high_visible_beauty_fails(self):
        issues = evaluate_scene_state_drift(
            {"prince_beauty_level": 15},
            {"beauty_level_visible_score": 80},
            10,
        )
        self.assertIn("state_drift_beauty_restored", {issue["rule_id"] for issue in issues})

    def test_deep_relationship_visual_drift_fails(self):
        issues = evaluate_scene_state_drift(
            {"relationship_state": {"prince_swallow": {"trust_level": 90, "loyalty_level": 90, "bond": "devoted_friend", "swallow_committed_to_prince": True}}},
            {"prince_swallow_close_together": False, "swallow_appears_loyal": False, "emotional_bond_visible": False, "characters_appear_unrelated": True},
            8,
        )
        rule_ids = {issue["rule_id"] for issue in issues}
        self.assertIn("state_drift_relationship_not_close", rule_ids)
        self.assertIn("state_drift_relationship_loyalty_missing", rule_ids)
        self.assertIn("state_drift_relationship_bond_missing", rule_ids)
        self.assertIn("state_drift_relationship_unrelated", rule_ids)

    def test_report_uses_vision_observations_by_scene(self):
        report = build_state_drift_qa_report(
            scene_state_ledger=[{"scene_number": 1, "state": {"ruby": False, "gold_leaf": 70}}],
            image_vision_qa_report={
                "status": "PASS",
                "results": [{"scene_number": 1, "observed_state": {"ruby_visible": True, "ruby_attached_to_prince": True, "gold_leaf_on_prince_percent": 70}}],
            },
        )
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("state_drift_ruby_restored_to_prince", {issue["rule_id"] for issue in report["issues"]})


if __name__ == "__main__":
    unittest.main()
