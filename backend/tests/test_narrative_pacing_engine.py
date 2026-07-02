import unittest

from app.services.narrative_pacing_engine import build_narrative_pacing_report


class TestNarrativePacingEngine(unittest.TestCase):
    def test_repeated_static_tempo_fails(self):
        ledger = [{"scene_number": i, "scene_id": f"scene_{i:02d}", "state": {}, "events": []} for i in range(1, 6)]
        report = build_narrative_pacing_report(ledger)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("narrative_pacing_repetition", {issue["rule_id"] for issue in report["issues"]})


if __name__ == "__main__":
    unittest.main()
