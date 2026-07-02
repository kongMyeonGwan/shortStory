import unittest

from app.services.emotion_curve_engine import build_emotion_curve_report


class TestEmotionCurveEngine(unittest.TestCase):
    def test_curve_labels_sacrifice_and_redemption(self):
        trace = {"scene_states": [{"scene_number": 1, "events": [{"type": "remove_ruby"}], "after": {}}, {"scene_number": 2, "events": [{"type": "heavenly_resolution"}], "after": {}}]}
        report = build_emotion_curve_report(trace)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual([r["emotion_label"] for r in report["scene_results"]], ["sacrifice", "redemption"])


if __name__ == "__main__":
    unittest.main()
