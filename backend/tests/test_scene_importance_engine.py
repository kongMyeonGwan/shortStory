import unittest

from app.services.scene_importance_engine import build_scene_importance_report


class TestSceneImportanceEngine(unittest.TestCase):
    def test_happy_prince_key_beat_gets_five_stars(self):
        ledger = [{"scene_number": 3, "scene_id": "scene_03", "state": {}, "events": [{"type": "remove_ruby"}]}]
        report = build_scene_importance_report(ledger)
        self.assertEqual(report["scene_results"][0]["star_rating"], 5)
        self.assertEqual(report["scene_results"][0]["candidate_count_hint"], 5)


if __name__ == "__main__":
    unittest.main()
