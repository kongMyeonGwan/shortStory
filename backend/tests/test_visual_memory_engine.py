import unittest

from app.services.visual_memory_engine import build_visual_memory_report, build_visual_memory_timeline_artifact


class TestVisualMemoryEngine(unittest.TestCase):
    def test_accumulates_palette_constraints(self):
        vision = {"results": [{"scene_number": 1, "observed_state": {"color_grading_observed": "cool blue gold", "lighting_style_observed": "moonlit", "location_observed": "city_square"}}, {"scene_number": 2, "observed_state": {}}]}
        report = build_visual_memory_report(vision)
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(report["visual_memory_constraints_by_scene"]["2"])
        timeline = build_visual_memory_timeline_artifact(report)
        self.assertIn("scene_01", timeline)


if __name__ == "__main__":
    unittest.main()
