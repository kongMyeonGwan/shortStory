import unittest

from app.services.director_composition_qa import build_director_composition_qa_report


class TestDirectorCompositionQA(unittest.TestCase):
    def test_unclear_transfer_and_hidden_object_fail(self):
        timeline = {
            "scene_03": {"director_composition_state": {"required_action": "asset_transfer", "required_visible_objects": ["ruby"], "primary_subjects": ["prince", "swallow"]}, "events": []}
        }
        vision = {"results": [{"scene_number": 3, "observed_state": {"transfer_action_clear": False, "primary_subject_clear": True, "important_object_visibility": {"ruby": False}, "composition_quality_score": 80, "focus_confusion": False}}]}

        report = build_director_composition_qa_report(timeline, vision)

        self.assertEqual(report["status"], "FAIL")
        rule_ids = {issue["rule_id"] for issue in report["issues"]}
        self.assertIn("transfer_action_unclear", rule_ids)
        self.assertIn("important_object_not_visible", rule_ids)


if __name__ == "__main__":
    unittest.main()
