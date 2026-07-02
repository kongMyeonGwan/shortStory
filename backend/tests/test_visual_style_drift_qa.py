import unittest

from app.services.visual_style_drift_qa import build_visual_style_drift_report


class TestVisualStyleDriftQA(unittest.TestCase):
    def test_render_style_drift_fails(self):
        vision = {"results": [{"scene_number": 2, "observed_state": {"render_style_observed": "photorealistic", "lighting_style_observed": "moonlit", "texture_style_observed": "painted canvas", "color_grading_observed": "cool blue gold"}}]}
        timeline = {"global_style_signature": {"render_style": "storybook painterly", "lighting_style": "moonlit", "texture_style": "painted canvas", "color_palette": "cool blue gold"}}

        report = build_visual_style_drift_report(vision, timeline)

        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["issues"][0]["rule_id"], "style_drift_detected")


if __name__ == "__main__":
    unittest.main()
