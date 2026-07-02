import unittest

from app.services.cinematic_score_engine import build_cinematic_score_report


class TestCinematicScoreEngine(unittest.TestCase):
    def test_scores_scene_and_movie(self):
        ledger = [{"scene_number": 1, "scene_id": "scene_01", "state": {}}]
        vision = {"results": [{"scene_number": 1, "status": "PASS", "observed_state": {"composition_quality_score": 94, "lighting_style_observed": "moonlit", "emotional_bond_visible": True, "transfer_action_clear": True, "primary_subject_clear": True}}]}
        report = build_cinematic_score_report(ledger, vision)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["scene_results"][0]["composition_score"], 94)
        self.assertIn("movie_overall_score", report)

    def test_low_scene_score_fails(self):
        ledger = [{"scene_number": 1, "scene_id": "scene_01", "state": {}}]
        vision = {"results": [{"scene_number": 1, "status": "FAIL", "observed_state": {"composition_quality_score": 20, "focus_confusion": True, "emotional_bond_visible": False, "transfer_action_clear": False, "primary_subject_clear": False}}]}
        composition = {"issues": [{"scene_number": 1, "rule_id": "composition_quality_low"}], "scene_results": [{"scene_number": 1}]}
        report = build_cinematic_score_report(ledger, vision, director_composition_qa_report=composition)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("cinematic_scene_score_too_low", {issue["rule_id"] for issue in report["issues"]})


if __name__ == "__main__":
    unittest.main()
