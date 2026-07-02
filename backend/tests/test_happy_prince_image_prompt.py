import unittest

from app.models import ScriptScene
from app.services.image_generator import apply_happy_prince_character_constraints


class TestHappyPrinceImagePrompt(unittest.TestCase):
    def test_swallow_constraints_distinguish_living_bird_from_statue(self):
        scene = ScriptScene(
            scene_number=1,
            narration="행복한 왕자와 작은 제비가 도시를 내려다보았습니다",
            image_prompt="The Happy Prince statue speaks with a swallow beside him",
        )

        prompt = apply_happy_prince_character_constraints(
            "The Happy Prince statue speaks with a swallow beside him",
            scene=scene,
            character_sheet="행복한 왕자와 제비",
        )

        self.assertIn("living small bird", prompt)
        self.assertIn("blue feathers", prompt)
        self.assertIn("white chest", prompt)
        self.assertIn("gilded gold-leaf statue", prompt)
        for forbidden in ["golden statue", "metallic bird", "bronze bird", "stone bird"]:
            self.assertIn(forbidden, prompt)
        self.assertIn("only the prince is the statue", prompt)
    def test_swallow_constraints_apply_to_inferred_statue_swallow_scene(self):
        scene = ScriptScene(
            scene_number=2,
            narration="작은 제비가 왕자를 도왔습니다",
            image_prompt="AS_STATUE, Swallow — elegant bird, bright eyes, sapphire eyes gone",
        )

        prompt = apply_happy_prince_character_constraints(
            "The swallow flies beside AS_STATUE with sapphire details",
            scene=scene,
            character_sheet="AS_STATUE: golden statue with sapphire eyes",
        )

        self.assertIn("living small bird", prompt)
        self.assertIn("blue feathers", prompt)
        self.assertIn("white chest", prompt)
        self.assertIn("metallic bird", prompt)


if __name__ == "__main__":
    unittest.main()
