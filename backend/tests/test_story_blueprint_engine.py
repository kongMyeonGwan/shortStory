"""Tests for story blueprint dataclasses and duration plan helpers."""
import unittest

from app.services.story_blueprint_engine import ExpandedScene, StoryBlueprintBeat, act_for_scene_number, build_duration_plan


class TestStoryBlueprintEngine(unittest.TestCase):
    def test_duration_plan_distribution_sums_to_target(self):
        plan = build_duration_plan(120, 20)
        self.assertEqual(plan.act_distribution, {"beginning": 5, "middle": 10, "ending": 5})
        self.assertEqual(sum(plan.act_distribution.values()), 20)

    def test_act_for_scene_number(self):
        plan = build_duration_plan(120, 20)
        self.assertEqual(act_for_scene_number(1, plan), "beginning")
        self.assertEqual(act_for_scene_number(6, plan), "middle")
        self.assertEqual(act_for_scene_number(20, plan), "ending")

    def test_story_blueprint_beat_to_dict(self):
        beat = StoryBlueprintBeat("b1", "beginning", "event", "purpose", ["hero"], ["ruby"], "hope", "ruby closeup", ["ruby"], 1)
        data = beat.to_dict()
        self.assertEqual(data["beat_id"], "b1")
        self.assertEqual(data["mandatory_visual_elements"], ["ruby"])

    def test_expanded_scene_to_beat_dict_contains_required_metadata(self):
        scene = ExpandedScene(
            scene_id="scene_01",
            parent_beat_id="b1",
            act="beginning",
            scene_role="event",
            beat_type="asset_transfer",
            event="remove_ruby",
            narrative_purpose="remove ruby",
            emotional_purpose="sacrifice",
            visual_anchor="ruby close-up",
            required_characters=["prince"],
            required_objects=["ruby"],
            mandatory_visual_elements=["ruby"],
            expected_duration_seconds=6.0,
            source_order=1,
        )
        data = scene.to_beat_dict(1)
        self.assertEqual(data["parent_beat_id"], "b1")
        self.assertEqual(data["scene_role"], "event")
        self.assertIn("mandatory_visual_elements", data)


if __name__ == "__main__":
    unittest.main()
