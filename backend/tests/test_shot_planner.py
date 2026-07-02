import unittest

from app.services.shot_planner import build_shot_plan_report


class TestShotPlanner(unittest.TestCase):
    def test_transfer_scene_plans_close_up(self):
        ledger = [{"scene_number": 2, "scene_id": "scene_02", "state": {}, "events": [{"type": "remove_ruby"}]}]
        report = build_shot_plan_report(ledger)
        self.assertEqual(report["scene_results"][0]["planned_shot_type"], "close_up")


if __name__ == "__main__":
    unittest.main()
