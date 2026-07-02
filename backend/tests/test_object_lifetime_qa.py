import unittest

from app.services.object_lifetime_qa import build_object_lifetime_qa_report


class TestObjectLifetimeQA(unittest.TestCase):
    def test_restored_object_without_event_fails(self):
        ledger = [
            {"scene_number": 1, "state": {"object_lifetime_state": {"sword": {"present": False, "count": 0, "unique": True}}}, "events": []},
        ]
        vision = {"results": [{"scene_number": 1, "observed_state": {"important_objects": {"sword": {"visible": True, "count": 1}}}}]}

        report = build_object_lifetime_qa_report(ledger, vision)

        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["issues"][0]["rule_id"], "object_restored_without_event")

    def test_duplicate_unique_object_without_event_fails(self):
        ledger = [
            {"scene_number": 2, "state": {"object_lifetime_state": {"key": {"present": True, "count": 1, "unique": True}}}, "events": []},
        ]
        vision = {"results": [{"scene_number": 2, "observed_state": {"important_objects": {"key": {"visible": True, "count": 2}}}}]}

        report = build_object_lifetime_qa_report(ledger, vision)

        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["issues"][0]["rule_id"], "object_duplicate_without_event")

    def test_legitimate_transfer_event_passes(self):
        ledger = [
            {
                "scene_number": 3,
                "state": {"object_lifetime_state": {"letter": {"present": True, "count": 1, "unique": True, "current_holder": "transferred"}}},
                "events": [{"type": "object_transfer", "state_delta": {"object_id": "letter"}}],
            },
        ]
        vision = {"results": [{"scene_number": 3, "observed_state": {"important_objects": {"letter": {"visible": True, "count": 1, "holder": "child"}}}}]}

        report = build_object_lifetime_qa_report(ledger, vision)

        self.assertEqual(report["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
