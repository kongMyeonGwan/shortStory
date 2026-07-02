"""Tests for Auto Repair Engine."""
import unittest

from app.services.auto_repair_engine import build_auto_repair_plan


class TestAutoRepairEngine(unittest.TestCase):
    def test_asset_transfer_failure_maps_to_image_regeneration(self):
        reports = {"image_story_alignment": {"status": "FAIL", "issues": [{"scene_number": 6, "rule_id": "asset_transfer_not_visualized", "reason": "ruby not visible"}]}}
        plan = build_auto_repair_plan(reports)
        self.assertEqual(plan["status"], "REPAIR_NEEDED")
        self.assertTrue(plan["can_auto_apply"])
        self.assertEqual(plan["actions"][0]["stage"], "image")
        self.assertEqual(plan["actions"][0]["scene_numbers"], [6])

    def test_story_density_failure_maps_to_unsafe_script_repair(self):
        reports = {"story_density": {"status": "FAIL", "issues": [{"rule_id": "story_density_too_sparse", "reason": "too sparse"}]}}
        plan = build_auto_repair_plan(reports)
        self.assertEqual(plan["status"], "REPAIR_NEEDED")
        self.assertFalse(plan["can_auto_apply"])
        self.assertEqual(plan["actions"][0]["stage"], "script")
        self.assertFalse(plan["actions"][0]["safe_v1"])

    def test_camera_repetition_maps_to_director_repair(self):
        reports = {"scene_diversity": {"status": "FAIL", "issues": [{"scene_number": 3, "rule_id": "camera_repetition_window", "reason": "wide repeated"}]}}
        plan = build_auto_repair_plan(reports)
        self.assertEqual(plan["status"], "REPAIR_NEEDED")
        self.assertFalse(plan["can_auto_apply"])

    def test_clean_reports_need_no_repair(self):
        reports = {"story_density": {"status": "PASS", "issues": []}}
        plan = build_auto_repair_plan(reports)
        self.assertEqual(plan["status"], "NO_REPAIR_NEEDED")
        self.assertEqual(plan["actions"], [])


if __name__ == "__main__":
    unittest.main()
