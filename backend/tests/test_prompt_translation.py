import unittest

from app.services.prompt_translation import (
    SceneContractState,
    _normalized_contract_block,
    build_happy_prince_canonical_context,
    resolve_prompt_conflicts,
    scene_contract_from_prompt,
    scene_contract_from_state,
)


class TestNormalizedContractPrinceLeak(unittest.TestCase):
    """Regression: the Happy-Prince 'statue, not a living human' clause must NOT
    leak into non-Happy-Prince stories (prince_is_statue unset -> None)."""

    def test_generic_story_has_no_prince_statue_clause(self):
        block = _normalized_contract_block(SceneContractState(scene_number=1))
        self.assertNotIn("prince", block)
        self.assertNotIn("living human", block)

    def test_happy_prince_keeps_statue_clause(self):
        block = _normalized_contract_block(
            SceneContractState(scene_number=1, prince_is_statue=True)
        )
        self.assertIn("prince_is_statue=true; prince is not a living human", block)

    def test_explicit_false_has_no_clause(self):
        block = _normalized_contract_block(
            SceneContractState(scene_number=1, prince_is_statue=False)
        )
        self.assertNotIn("living human", block)


class TestPromptTranslationConflictResolver(unittest.TestCase):
    def test_parses_scene_contract_from_prompt(self):
        contract = scene_contract_from_prompt(
            "CURRENT SCENE STATE: scene_04 ruby=false left_sapphire=true right_sapphire=false gold_leaf=40 lead_exposed=true."
        )

        self.assertEqual(contract.scene_number, 4)
        self.assertFalse(contract.ruby_attached)
        self.assertTrue(contract.left_sapphire_attached)
        self.assertFalse(contract.right_sapphire_attached)
        self.assertEqual(contract.gold_leaf_percent, 40)
        self.assertTrue(contract.lead_exposed)

    def test_prefers_machine_readable_state_over_conflicting_text(self):
        contract = scene_contract_from_state(
            {"scene_number": 5, "ruby": False, "left_sapphire": False, "right_sapphire": True, "gold_leaf": 10},
            "CURRENT SCENE STATE: scene_05 ruby=true left_sapphire=true right_sapphire=true gold_leaf=100.",
        )

        self.assertFalse(contract.ruby_attached)
        self.assertFalse(contract.left_sapphire_attached)
        self.assertTrue(contract.right_sapphire_attached)
        self.assertEqual(contract.gold_leaf_percent, 10)

    def test_ruby_false_removes_prince_ruby_claims(self):
        prompt = (
            "The prince has a ruby on his sword. "
            "A ruby attached to the hilt gleams. "
            "The swallow carries a detached red jewel."
        )
        resolved = resolve_prompt_conflicts(prompt, SceneContractState(ruby_attached=False, prince_is_statue=True))
        lower = resolved.lower()

        self.assertNotIn("ruby on his sword", lower)
        self.assertNotIn("ruby attached to the hilt", lower)
        self.assertIn("detached red jewel", lower)
        self.assertIn("ruby_attached=false", lower)

    def test_removed_sapphires_remove_intact_eye_claims(self):
        prompt = "The statue has bright sapphire eyes intact. Both sapphire eyes gleam above the city."
        resolved = resolve_prompt_conflicts(
            prompt,
            SceneContractState(left_sapphire_attached=False, right_sapphire_attached=False),
        ).lower()

        self.assertNotIn("sapphire eyes intact", resolved)
        self.assertNotIn("both sapphire eyes gleam", resolved)
        self.assertIn("left_sapphire_attached=false", resolved)
        self.assertIn("right_sapphire_attached=false", resolved)

    def test_low_gold_and_lead_exposed_remove_restored_gold_claims(self):
        prompt = "A fully golden splendid gold statue stands restored to polished full gold."
        resolved = resolve_prompt_conflicts(
            prompt,
            SceneContractState(gold_leaf_percent=5, lead_exposed=True, prince_is_statue=True),
        ).lower()

        self.assertNotIn("fully golden", resolved)
        self.assertNotIn("polished full gold", resolved)
        self.assertIn("gold_leaf=5", resolved)
        self.assertIn("lead_exposed=true", resolved)

    def test_living_swallow_removes_positive_metallic_bird_but_keeps_negative_prohibition(self):
        prompt = (
            "A metallic bird perches beside him. "
            "The swallow must NEVER render as a metallic bird."
        )
        resolved = resolve_prompt_conflicts(prompt, SceneContractState(swallow_alive=True)).lower()

        self.assertNotIn("a metallic bird perches", resolved)
        self.assertIn("never render as a metallic bird", resolved)
        self.assertIn("swallow_alive=true", resolved)

    def test_canonical_context_respects_removed_assets(self):
        context = build_happy_prince_canonical_context(
            SceneContractState(ruby_attached=False, left_sapphire_attached=False, right_sapphire_attached=False, gold_leaf_percent=0, lead_exposed=True, swallow_alive=True),
            "The Happy Prince and swallow",
        ).lower()

        self.assertIn("ruby is not attached", context)
        self.assertIn("both sapphire eyes are missing", context)
        self.assertIn("mostly dull gray lead", context)
        self.assertNotIn("he has a ruby", context)


if __name__ == "__main__":
    unittest.main()
