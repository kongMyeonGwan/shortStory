import unittest

from app.services.symbol_visual_consistency_qa import build_symbol_visual_consistency_report


class TestSymbolVisualConsistencyQA(unittest.TestCase):
    def test_consistent_symbols_pass(self):
        report = build_symbol_visual_consistency_report(
            scene_state_ledger=[{"scene_number": 1, "state": {"ruby": False, "symbol_state": {"ruby": "sacrifice_beginning"}}}],
            image_vision_qa_report={"results": [{"scene_number": 1, "observed_state": {"ruby_attached_to_prince": False}}]},
        )
        self.assertEqual(report["status"], "PASS")
        self.assertIn("ruby_color", report["skipped_signature_fields"])

    def test_ruby_restored_symbol_fails(self):
        report = build_symbol_visual_consistency_report(
            scene_state_ledger=[{"scene_number": 1, "state": {"ruby": False, "symbol_state": {"ruby": "sacrifice_beginning"}}}],
            image_vision_qa_report={"results": [{"scene_number": 1, "observed_state": {"ruby_attached_to_prince": True}}]},
        )
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("symbol_visual_ruby_restored", {issue["rule_id"] for issue in report["issues"]})

    def test_lead_symbol_missing_fails(self):
        report = build_symbol_visual_consistency_report(
            scene_state_ledger=[{"scene_number": 3, "state": {"lead_exposed": True, "symbol_state": {"lead_heart": "true_goodness"}}}],
            image_vision_qa_report={"results": [{"scene_number": 3, "observed_state": {"lead_exposed_visible": False}}]},
        )
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("symbol_visual_lead_not_visible", {issue["rule_id"] for issue in report["issues"]})


if __name__ == "__main__":
    unittest.main()
