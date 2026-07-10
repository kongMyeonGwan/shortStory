import unittest

from app.models import Script, ScriptScene
from app.services.story_engine.profiles import detect_profile, get_profile, list_profiles


class TestStoryEngineProfiles(unittest.TestCase):
    def test_detects_happy_prince_profile(self):
        script = Script(
            title="행복한 왕자",
            character_sheet="Happy Prince statue and blue swallow",
            scenes=[ScriptScene(scene_number=1, narration="제비와 행복한 왕자", image_prompt="ruby sapphire statue")],
        )

        profile = detect_profile("행복한 왕자", script)

        self.assertEqual(profile.ruleset, "happy_prince")
        self.assertIn("ruby_attached_to_prince", profile.vision_observation_fields)
        self.assertIn("ruby_transfer_visible", profile.vision_observation_fields)

    def test_falls_back_to_generic_profile(self):
        script = Script(
            title="일반 이야기",
            character_sheet="A child and a tree",
            scenes=[ScriptScene(scene_number=1, narration="아이가 나무를 보았습니다", image_prompt="tree")],
        )

        profile = detect_profile("일반 이야기", script)

        self.assertEqual(profile.ruleset, "generic")

    def test_profiles_expose_required_callables(self):
        for profile in list_profiles():
            self.assertTrue(callable(profile.initial_state))
            self.assertTrue(callable(profile.detect))
            self.assertTrue(callable(profile.extract_events))
            self.assertTrue(callable(profile.apply_event))
            self.assertTrue(callable(profile.enforce_invariants))
            self.assertTrue(callable(profile.flatten_state))
            self.assertTrue(callable(profile.render_scene_prompt))
            self.assertTrue(callable(profile.continuity_qa))
            self.assertTrue(callable(profile.drift_qa))
            self.assertTrue(callable(profile.final_story_qa))

    def test_get_profile_unknown_returns_generic(self):
        self.assertEqual(get_profile("missing").ruleset, "generic")

    def test_generic_profile_is_story_neutral(self):
        profile = get_profile("generic")

        self.assertNotIn("ruby_attached_to_prince", profile.vision_observation_fields)
        self.assertIn("gift", profile.object_aliases)
        self.assertIn("object_transferred", {event["event_type"] for event in profile.extract_events(
            ScriptScene(scene_number=2, narration="그는 선물을 건네주었어요", image_prompt="a gift is delivered"),
            profile.initial_state(),
        )})

    def test_happy_prince_initial_state_has_ownership_and_emotion(self):
        state = get_profile("happy_prince").initial_state()

        self.assertEqual(state["asset_state"]["ruby"]["current_holder"], "prince_statue")
        self.assertEqual(state["asset_state"]["ruby"]["attached_to"], "prince_statue")
        self.assertIsNone(state["asset_state"]["ruby"]["transfer_event"])
        self.assertEqual(state["character_state"]["swallow"]["emotion"], "loyal")
        self.assertEqual(state["emotion_state"]["prince"], "sorrowful")

    def test_generic_initial_state_has_emotion_bucket(self):
        state = get_profile("generic").initial_state()

        self.assertIn("emotion_state", state)
        self.assertEqual(state["emotion_state"], {})

    def test_profiles_expose_relationship_state_bucket(self):
        happy_state = get_profile("happy_prince").initial_state()
        generic_state = get_profile("generic").initial_state()

        self.assertIn("relationship_state", happy_state)
        self.assertIn("prince_swallow", happy_state["relationship_state"])
        self.assertEqual(happy_state["relationship_state"]["prince_swallow"]["bond"], "strangers")
        self.assertIn("relationship_state", generic_state)
        self.assertEqual(generic_state["relationship_state"], {})

    def test_happy_prince_profile_exposes_relationship_vision_fields(self):
        fields = get_profile("happy_prince").vision_observation_fields

        self.assertIn("prince_swallow_close_together", fields)
        self.assertIn("swallow_appears_loyal", fields)
        self.assertIn("emotional_bond_visible", fields)
        self.assertIn("characters_appear_unrelated", fields)

    def test_profiles_expose_memory_state_bucket(self):
        self.assertIn("memory_state", get_profile("happy_prince").initial_state())
        self.assertEqual(get_profile("happy_prince").initial_state()["memory_state"], {})
        self.assertIn("memory_state", get_profile("generic").initial_state())
        self.assertEqual(get_profile("generic").initial_state()["memory_state"], {})

    def test_profiles_expose_consequence_state_bucket(self):
        self.assertIn("consequence_state", get_profile("happy_prince").initial_state())
        self.assertEqual(get_profile("happy_prince").initial_state()["consequence_state"], {})
        self.assertIn("consequence_state", get_profile("generic").initial_state())
        self.assertEqual(get_profile("generic").initial_state()["consequence_state"], {})

    def test_profiles_expose_theme_state_bucket(self):
        happy_theme = get_profile("happy_prince").initial_state()["theme_state"]

        self.assertEqual(happy_theme["sacrifice"], 0)
        self.assertEqual(happy_theme["compassion"], 0)
        self.assertEqual(happy_theme["charity"], 0)
        self.assertEqual(happy_theme["love"], 0)
        self.assertEqual(happy_theme["redemption"], 0)
        self.assertIn("theme_state", get_profile("generic").initial_state())
        self.assertEqual(get_profile("generic").initial_state()["theme_state"], {})

    def test_profiles_expose_symbol_and_arc_buckets(self):
        happy_state = get_profile("happy_prince").initial_state()
        generic_state = get_profile("generic").initial_state()

        self.assertIn("symbol_state", happy_state)
        self.assertIn("character_arc_state", happy_state)
        self.assertEqual(happy_state["character_arc_state"]["prince_arc"], ["beautiful"])
        self.assertEqual(happy_state["character_arc_state"]["swallow_arc"], ["wandering"])
        self.assertIn("symbol_state", generic_state)
        self.assertIn("character_arc_state", generic_state)
        self.assertIn("callback_state", happy_state)
        self.assertEqual(happy_state["callback_state"], {})
        self.assertIn("callback_state", generic_state)


if __name__ == "__main__":
    unittest.main()
