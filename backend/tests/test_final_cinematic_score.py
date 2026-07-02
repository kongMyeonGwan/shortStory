"""Tests for Final Cinematic Score."""
import unittest

from app.services.final_cinematic_score import build_final_cinematic_score_report


class TestFinalCinematicScore(unittest.TestCase):
    def test_all_pass_reports_score_above_threshold(self):
        reports = {
            "cinematic_score": {"status": "PASS", "movie_overall_score": 96, "issues": []},
            "final_story_qa": {"status": "PASS", "issues": []},
            "subtitle_qa": {"sheets_status": "PASS", "issues": []},
            "final_mp4_qa": {"status": "PASS", "issues": []},
        }
        report = build_final_cinematic_score_report(reports)
        self.assertEqual(report["status"], "PASS")
        self.assertGreaterEqual(report["final_score"], 90)

    def test_hard_subtitle_failure_fails(self):
        reports = {
            "cinematic_score": {"status": "PASS", "movie_overall_score": 96, "issues": []},
            "subtitle_qa": {"sheets_status": "FAIL", "issues": [{"rule_id": "subtitle_broken"}]},
        }
        report = build_final_cinematic_score_report(reports)
        self.assertEqual(report["status"], "FAIL")
        self.assertTrue(report["repair_required"])

    def test_score_below_threshold_fails(self):
        reports = {"cinematic_score": {"status": "PASS", "movie_overall_score": 60, "issues": []}}
        report = build_final_cinematic_score_report(reports, threshold=90)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("final_score_below_threshold", report["repair_triggers"])

    def test_weakest_dimensions_returned(self):
        reports = {"cinematic_score": {"status": "PASS", "movie_overall_score": 80, "issues": []}, "scene_diversity": {"status": "FAIL", "issues": [{"rule_id": "camera"}]}}
        report = build_final_cinematic_score_report(reports)
        self.assertTrue(report["weakest_dimensions"])


if __name__ == "__main__":
    unittest.main()
