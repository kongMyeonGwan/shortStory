import unittest

from app.services.director_report import build_director_report


class TestDirectorReport(unittest.TestCase):
    def test_reports_weakest_scene_and_movie_score(self):
        score_report = {"status": "PASS", "movie_overall_score": 96, "dimension_averages": {"composition_score": 94, "lighting_score": 96, "emotion_score": 95, "visual_storytelling_score": 97, "character_score": 100, "symbolism_score": 98, "continuity_score": 100}, "weakest_scenes": [{"scene_number": 8, "overall_scene_score": 84, "weak_dimensions": ["composition_score"], "reason": "Low score dimensions: composition_score"}]}
        report = build_director_report(score_report)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["movie_score"]["overall"], 96)
        self.assertEqual(report["weakest_scenes_top3"][0]["scene_number"], 8)


if __name__ == "__main__":
    unittest.main()
