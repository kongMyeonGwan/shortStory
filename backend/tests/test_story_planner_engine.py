"""Tests for Story Planner Engine."""
import unittest

from app.services.story_planner_engine import build_story_plan


class TestStoryPlannerEngine(unittest.TestCase):
    def test_happy_prince_plan_contains_required_events_and_dependencies(self):
        plan = build_story_plan(120, "행복한 왕자", requested_ruleset="happy_prince")
        self.assertEqual(plan["ruleset"], "happy_prince")
        required = set(plan["required_events"])
        for event in ["remove_ruby", "deliver_ruby", "remove_gold_leaf", "swallow_dies", "heavenly_resolution"]:
            self.assertIn(event, required)
        events = {event["event_id"]: event for event in plan["events"]}
        self.assertIn("remove_ruby", events["deliver_ruby"]["dependencies"])
        self.assertIn("ruby_charity_consequence", events["deliver_ruby"]["consequences"])

    def test_generic_plan_has_core_chain(self):
        plan = build_story_plan(60, "일반 이야기")
        self.assertEqual(plan["ruleset"], "generic")
        self.assertIn("central_problem", plan["required_events"])
        self.assertIn("resolution", plan["required_events"])
        self.assertNotIn("remove_ruby", plan["required_events"])

    def test_profile_override_can_force_generic(self):
        plan = build_story_plan(60, "행복한 왕자", requested_ruleset="generic")

        self.assertEqual(plan["ruleset"], "generic")
        self.assertNotIn("remove_ruby", plan["required_events"])

    def test_density_expectations_scale_with_duration(self):
        short = build_story_plan(60, "행복한 왕자")
        long = build_story_plan(240, "행복한 왕자")
        self.assertGreater(
            long["density_expectations"]["min_information_units"],
            short["density_expectations"]["min_information_units"],
        )


if __name__ == "__main__":
    unittest.main()
