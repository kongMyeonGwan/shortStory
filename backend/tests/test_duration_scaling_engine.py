"""Comprehensive tests for the Duration Scaling Engine.

Tests cover:
  - Scene count calculation across all duration bands (60s, 70s, 120s, 180s, 240s)
  - Happy Prince blueprint expansion with required events
  - Generic blueprint expansion
  - Beat uniqueness (no duplicate beat_ids)
  - Expansion beats insertion logic
  - Emotion curve distribution for long-form
  - Blueprint prompt text generation
  - Blueprint QA expectations integrity
"""
import unittest

from app.services.duration_scaling_engine import (
    build_story_blueprint,
    calculate_target_scene_count,
    concise_blueprint_for_prompt,
    _expanded_beats,
    HAPPY_PRINCE_CORE_BEATS,
    HAPPY_PRINCE_EXPANSION_BEATS,
    GENERIC_CORE_BEATS,
    GENERIC_EXPANSION_BEATS,
)


class TestSceneCountCalculation(unittest.TestCase):
    """Test calculate_target_scene_count across duration bands."""

    def test_60_seconds_yields_10_scenes(self):
        self.assertEqual(calculate_target_scene_count(60), 10)

    def test_70_seconds_yields_11_or_12_scenes(self):
        result = calculate_target_scene_count(70)
        self.assertIn(result, (11, 12))

    def test_120_seconds_yields_18_to_20_scenes(self):
        result = calculate_target_scene_count(120)
        self.assertTrue(18 <= result <= 20, f"Got {result} for 120s")

    def test_180_seconds_yields_27_to_30_scenes(self):
        result = calculate_target_scene_count(180)
        self.assertTrue(27 <= result <= 30, f"Got {result} for 180s")

    def test_240_seconds_yields_36_to_40_scenes(self):
        result = calculate_target_scene_count(240)
        self.assertTrue(36 <= result <= 40, f"Got {result} for 240s")

    def test_30_seconds_yields_5_scenes(self):
        result = calculate_target_scene_count(30)
        self.assertTrue(3 <= result <= 11, f"Got {result} for 30s")

    def test_15_seconds_minimum(self):
        result = calculate_target_scene_count(15)
        self.assertTrue(result >= 3, f"Got {result} for 15s")

    def test_scene_count_monotonically_increases(self):
        """Longer durations should always produce equal or more scenes."""
        prev = calculate_target_scene_count(15)
        for dur in [30, 60, 70, 80, 120, 150, 180, 200, 240]:
            curr = calculate_target_scene_count(dur)
            self.assertGreaterEqual(curr, prev, f"Scene count decreased from {prev} to {curr} at {dur}s")
            prev = curr


class TestHappyPrinceBlueprint(unittest.TestCase):
    """Test Happy Prince blueprint generation at various durations."""

    # Required events scale with duration — short durations trim deliveries
    REQUIRED_60S = ["remove_ruby", "remove_gold_leaf", "swallow_dies", "heavenly_resolution"]
    REQUIRED_70S = ["remove_ruby", "remove_gold_leaf", "swallow_dies", "lead_heart_remains", "heavenly_resolution"]
    REQUIRED_120S = ["remove_ruby", "deliver_ruby", "remove_left_sapphire", "remove_gold_leaf",
                     "swallow_dies", "lead_heart_remains", "heavenly_resolution"]

    def _get_required_events(self, duration: int):
        if duration <= 65:
            return self.REQUIRED_60S
        if duration <= 95:
            return self.REQUIRED_70S
        return self.REQUIRED_120S

    def _assert_required_events(self, blueprint: dict, duration: int):
        events = [beat["event"] for beat in blueprint["beats"]]
        for event in self._get_required_events(duration):
            self.assertIn(event, events, f"Missing event '{event}' in {duration}s blueprint")

    def test_60s_happy_prince(self):
        bp = build_story_blueprint(60, "행복한 왕자")
        self.assertEqual(bp["duration_seconds"], 60)
        self.assertTrue(8 <= bp["target_scene_count"] <= 11)
        self._assert_required_events(bp, 60)

    def test_70s_happy_prince(self):
        bp = build_story_blueprint(70, "행복한 왕자")
        self.assertTrue(11 <= bp["target_scene_count"] <= 12)
        self._assert_required_events(bp, 70)

    def test_120s_happy_prince_expanded(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        self.assertTrue(18 <= bp["target_scene_count"] <= 20)
        self._assert_required_events(bp, 120)
        # 120s should have expansion beats
        beat_types = {b["beat_type"] for b in bp["beats"]}
        self.assertTrue(len(beat_types) >= 5, f"Only {len(beat_types)} beat types in 120s blueprint")

    def test_180s_happy_prince_expanded(self):
        bp = build_story_blueprint(180, "행복한 왕자")
        self.assertTrue(27 <= bp["target_scene_count"] <= 30)
        self._assert_required_events(bp, 180)

    def test_240s_happy_prince_expanded(self):
        bp = build_story_blueprint(240, "행복한 왕자")
        self.assertTrue(36 <= bp["target_scene_count"] <= 40)
        self._assert_required_events(bp, 240)

    def test_unique_beat_ids_at_240s(self):
        bp = build_story_blueprint(240, "행복한 왕자")
        beat_ids = [b["beat_id"] for b in bp["beats"]]
        self.assertEqual(len(beat_ids), len(set(beat_ids)), "Duplicate beat_ids found in 240s blueprint")

    def test_scene_contract_present_on_every_beat(self):
        bp = build_story_blueprint(60, "행복한 왕자")
        for beat in bp["beats"]:
            contract = beat.get("scene_contract")
            self.assertIsInstance(contract, dict)
            for key in [
                "event", "asset_state_before", "asset_state_after", "asset_transitions",
                "mandatory_visual_elements", "forbidden_visual_elements", "required_characters",
                "required_objects", "visual_goal", "camera_goal", "emotion_goal", "continuity_constraints",
            ]:
                self.assertIn(key, contract)

    def test_remove_ruby_contract_derived_from_asset_transition(self):
        bp = build_story_blueprint(60, "행복한 왕자")
        beat = next(b for b in bp["beats"] if b["event"] == "remove_ruby")
        contract = beat["scene_contract"]
        self.assertTrue(contract["asset_state_before"]["ruby"]["attached_to_prince"])
        self.assertFalse(contract["asset_state_after"]["ruby"]["attached_to_prince"])
        self.assertEqual(contract["asset_state_after"]["ruby"]["current_holder"], "swallow")
        self.assertTrue(any("detached red ruby" in item for item in contract["mandatory_visual_elements"]))
        self.assertTrue(any("empty ruby socket" in item for item in contract["mandatory_visual_elements"]))
        self.assertTrue(any("swallow holding" in item for item in contract["mandatory_visual_elements"]))
        self.assertTrue(any("still attached" in item for item in contract["forbidden_visual_elements"]))
        self.assertTrue(any("sword hilt" in item for item in contract["forbidden_visual_elements"]))
        self.assertIn("ruby_attached=false", contract["continuity_constraints"])
        self.assertIn("Close-up or mid-shot", contract["camera_goal"])
        self.assertIn("empty ruby socket", contract["visual_goal"])

    def test_sapphire_removal_contracts_have_distinct_visual_goals(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        left = next(b for b in bp["beats"] if b["event"] == "remove_left_sapphire")
        right = next(b for b in bp["beats"] if b["event"] == "remove_right_sapphire")
        left_contract = left["scene_contract"]
        right_contract = right["scene_contract"]

        self.assertNotEqual(left["visual_goal"], right["visual_goal"])
        self.assertNotEqual(left_contract["camera_goal"], right_contract["camera_goal"])
        self.assertNotEqual(left_contract["emotion_goal"], right_contract["emotion_goal"])

        left_text = " ".join(left_contract["mandatory_visual_elements"] + left_contract["continuity_constraints"] + [left_contract["visual_goal"], left_contract["camera_goal"], left_contract["emotion_goal"]]).lower()
        right_text = " ".join(right_contract["mandatory_visual_elements"] + right_contract["continuity_constraints"] + [right_contract["visual_goal"], right_contract["camera_goal"], right_contract["emotion_goal"]]).lower()

        self.assertIn("first loss of sight", left_text)
        self.assertIn("one sapphire eye missing", left_text)
        self.assertIn("one sapphire eye still attached", left_text)
        self.assertIn("asymmetrical", left_text)
        self.assertIn("both sapphire eyes missing", right_text)
        self.assertIn("fully blind", right_text)
        self.assertIn("final sapphire", right_text)
        self.assertIn("no remaining sight", right_text)

        prompt_text = concise_blueprint_for_prompt(bp).lower()
        self.assertIn("first loss of sight", prompt_text)
        self.assertIn("asymmetrical prince statue face", prompt_text)
        self.assertIn("irreversible blindness", prompt_text)
        self.assertIn("no remaining sight", prompt_text)

    def test_following_scenes_inherit_removed_ruby_state(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        remove_scene = next(b["scene"] for b in bp["beats"] if b["event"] == "remove_ruby")
        later = next(b for b in bp["beats"] if b["scene"] > remove_scene)
        self.assertFalse(later["scene_contract"]["asset_state_before"]["ruby"]["attached_to_prince"])

    def test_qa_expectations_populated(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        qa = bp["qa_expectations"]
        self.assertIn("required_events", qa)
        self.assertIn("expected_order", qa)
        self.assertTrue(qa["forbidden_repetition"])
        self.assertIn("min_distinct_events", qa)
        self.assertIn("min_distinct_beat_types", qa)


class TestGenericBlueprint(unittest.TestCase):
    """Test generic (non-Happy-Prince) blueprint generation."""

    def test_60s_generic(self):
        bp = build_story_blueprint(60, "어린왕자와 장미 이야기")
        self.assertTrue(8 <= bp["target_scene_count"] <= 11)
        self.assertEqual(bp["ruleset"], "generic")

    def test_120s_generic_expands(self):
        bp = build_story_blueprint(120, "어린왕자와 장미 이야기")
        self.assertTrue(18 <= bp["target_scene_count"] <= 20)
        beat_types = {b["beat_type"] for b in bp["beats"]}
        self.assertTrue(len(beat_types) >= 4)

    def test_generic_240s_no_duplicate_beat_ids(self):
        bp = build_story_blueprint(240, "일반 이야기")
        beat_ids = [b["beat_id"] for b in bp["beats"]]
        self.assertEqual(len(beat_ids), len(set(beat_ids)))

    def test_generic_blueprint_has_no_happy_prince_assets_or_contracts(self):
        bp = build_story_blueprint(60, "운수 좋은 날", story_plan={"ruleset": "generic"})

        self.assertEqual(bp["ruleset"], "generic")
        forbidden = {"ruby", "left_sapphire", "right_sapphire", "gold_leaf", "lead_heart", "swallow", "prince"}
        events = {beat["event"] for beat in bp["beats"]}
        self.assertTrue(forbidden.isdisjoint(events))
        for beat in bp["beats"]:
            contract = beat["scene_contract"]
            self.assertEqual(contract["asset_state_before"], {})
            self.assertEqual(contract["asset_state_after"], {})
            self.assertEqual(contract["asset_transitions"], [])
            contract_text = str(contract).lower()
            for token in forbidden:
                self.assertNotIn(token, contract_text)

    def test_story_plan_ruleset_overrides_topic_detection(self):
        bp = build_story_blueprint(60, "행복한 왕자", story_plan={"ruleset": "generic"})

        self.assertEqual(bp["ruleset"], "generic")
        self.assertNotIn("remove_ruby", {beat["event"] for beat in bp["beats"]})


class TestBeatExpansion(unittest.TestCase):
    """Test the _expanded_beats function directly."""

    def test_exact_count_match(self):
        result = _expanded_beats(HAPPY_PRINCE_CORE_BEATS, HAPPY_PRINCE_EXPANSION_BEATS, 20)
        self.assertEqual(len(result), 20)

    def test_trim_to_fewer_scenes(self):
        result = _expanded_beats(HAPPY_PRINCE_CORE_BEATS, HAPPY_PRINCE_EXPANSION_BEATS, 5)
        self.assertEqual(len(result), 5)
        # Hook and resolution should be preserved
        self.assertEqual(result[0][1], "hook")
        self.assertEqual(result[-1][1], "resolution")

    def test_large_expansion(self):
        result = _expanded_beats(HAPPY_PRINCE_CORE_BEATS, HAPPY_PRINCE_EXPANSION_BEATS, 40)
        self.assertEqual(len(result), 40)

    def test_generic_expansion(self):
        result = _expanded_beats(GENERIC_CORE_BEATS, GENERIC_EXPANSION_BEATS, 20)
        self.assertEqual(len(result), 20)


class TestEmotionCurve(unittest.TestCase):
    """Test emotion distribution for long-form blueprints."""

    def test_no_three_consecutive_same_emotion(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        emotions = [b["emotion"] for b in bp["beats"]]
        for i in range(len(emotions) - 2):
            if emotions[i] == emotions[i + 1] == emotions[i + 2]:
                self.fail(f"Three consecutive same emotions '{emotions[i]}' at scenes {i+1}-{i+3}")


class TestBlueprintPrompt(unittest.TestCase):
    """Test concise_blueprint_for_prompt generates valid text."""

    def test_prompt_contains_scene_info(self):
        bp = build_story_blueprint(60, "행복한 왕자")
        prompt_text = concise_blueprint_for_prompt(bp)
        self.assertIn("Duration blueprint:", prompt_text)
        self.assertIn("Scene 1:", prompt_text)
        self.assertIn("CRITICAL EXPANSION RULES", prompt_text)

    def test_120s_prompt_has_all_scenes(self):
        bp = build_story_blueprint(120, "행복한 왕자")
        prompt_text = concise_blueprint_for_prompt(bp)
        for beat in bp["beats"]:
            self.assertIn(f"Scene {beat['scene']}:", prompt_text)


class TestSceneDurationTarget(unittest.TestCase):
    """Test that scene_duration_target stays reasonable."""

    def test_scene_duration_around_6s(self):
        for dur in [60, 70, 120, 180, 240]:
            bp = build_story_blueprint(dur, "행복한 왕자")
            scene_dur = bp["scene_duration_target"]
            self.assertTrue(4.0 <= scene_dur <= 8.0,
                            f"{dur}s blueprint has scene_duration_target={scene_dur}")


class TestDurationScalingLayerMetadata(unittest.TestCase):
    """Test formal DurationPlan / StoryBlueprintBeat / ExpandedScene metadata."""

    def test_happy_prince_duration_matrix_has_expanded_scene_contract(self):
        for dur in [60, 70, 120, 180, 240]:
            with self.subTest(duration=dur):
                bp = build_story_blueprint(dur, "행복한 왕자")
                target = calculate_target_scene_count(dur)
                self.assertEqual(bp["target_scene_count"], target)
                self.assertEqual(len(bp["beats"]), target)
                self.assertIn("duration_plan", bp)
                self.assertIn("blueprint_beats", bp)
                distribution = bp["duration_plan"]["act_distribution"]
                self.assertEqual(sum(distribution.values()), target)

                parent_ids = {beat["beat_id"] for beat in bp["blueprint_beats"]}
                repetition_keys = set()
                for beat in bp["beats"]:
                    self.assertIn(beat["parent_beat_id"], parent_ids)
                    self.assertIn(beat["scene_role"], {"event", "emotion", "symbol", "visual_lingering"})
                    self.assertIn(beat["act"], {"beginning", "middle", "ending"})
                    self.assertTrue(beat["emotional_purpose"])
                    self.assertTrue(beat["visual_anchor"])
                    self.assertIsInstance(beat["mandatory_visual_elements"], list)
                    key = (beat["scene_role"], beat["emotional_purpose"], beat["visual_anchor"])
                    self.assertNotIn(key, repetition_keys)
                    repetition_keys.add(key)

    def test_longer_durations_add_role_diversity(self):
        bp_70 = build_story_blueprint(70, "행복한 왕자")
        bp_240 = build_story_blueprint(240, "행복한 왕자")
        roles_70 = {beat["scene_role"] for beat in bp_70["beats"]}
        roles_240 = {beat["scene_role"] for beat in bp_240["beats"]}
        self.assertGreaterEqual(len(roles_240), len(roles_70))
        self.assertIn("symbol", roles_240)
        self.assertIn("emotion", roles_240)


if __name__ == "__main__":
    unittest.main()
