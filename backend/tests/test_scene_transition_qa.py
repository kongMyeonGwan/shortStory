import unittest

from app.services.scene_transition_qa import build_scene_transition_qa_report


class TestSceneTransitionQA(unittest.TestCase):
    def test_unjustified_time_shift_fails(self):
        timeline = {
            "scene_01": {"transition_state": {"time_of_day": "night", "location": "city_square", "weather": "snow", "camera_direction": "wide"}, "events": []},
            "scene_02": {"transition_state": {"time_of_day": "night", "location": "city_square", "weather": "snow", "camera_direction": "wide"}, "events": []},
        }
        vision = {"results": [{"scene_number": 2, "observed_state": {"time_of_day_observed": "day", "location_observed": "city_square", "weather_observed": "snow", "camera_direction_observed": "wide"}}]}

        report = build_scene_transition_qa_report(timeline, vision)

        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["issues"][0]["rule_id"], "time_continuity_broken")


if __name__ == "__main__":
    unittest.main()
