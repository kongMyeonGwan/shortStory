import unittest

from app.services.script_generator import (
    enforce_happy_prince_remove_ruby_scene_contract,
    enforce_happy_prince_sapphire_transfer_image_prompts,
    enforce_mandatory_visual_elements_in_narration,
    narration_safe_alias,
)


class TestScriptGeneratorMandatoryNarration(unittest.TestCase):
    def test_injects_missing_prince_from_blueprint_mandatory_elements(self):
        scenes = [{
            "scene_number": 10,
            "narration": "그들의 희생은 **하늘에서**\n\n**영원히 빛났습니다**",
            "image_prompt": "The prince and swallow in heaven",
        }]
        blueprint = {
            "beats": [{
                "scene": 10,
                "scene_contract": {"mandatory_visual_elements": ["prince"]},
            }]
        }

        enforce_mandatory_visual_elements_in_narration(scenes, blueprint, "ko")

        self.assertIn("왕자", scenes[0]["narration"].replace("**", ""))
        self.assertIn("그들의 희생", scenes[0]["narration"])

    def test_does_not_duplicate_existing_alias(self):
        scenes = [{
            "scene_number": 10,
            "narration": "왕자의 희생은 **하늘에서**\n\n**영원히 빛났습니다**",
            "image_prompt": "The prince and swallow in heaven",
        }]
        blueprint = {
            "beats": [{
                "scene": 10,
                "scene_contract": {"mandatory_visual_elements": ["prince"]},
            }]
        }

        enforce_mandatory_visual_elements_in_narration(scenes, blueprint, "ko")

        self.assertEqual(scenes[0]["narration"].replace("**", "").count("왕자"), 1)
    def test_image_visual_phrases_become_short_korean_aliases(self):
        scenes = [{
            "scene_number": 2,
            "narration": "왕자는 **제비에게**\n\n부탁했어요",
            "image_prompt": "ruby transfer",
        }]
        blueprint = {
            "beats": [{
                "scene": 2,
                "scene_contract": {"mandatory_visual_elements": ["detached red ruby", "swallow carrying red ruby"]},
            }]
        }

        enforce_mandatory_visual_elements_in_narration(scenes, blueprint, "ko")
        narration = scenes[0]["narration"]

        self.assertNotIn("detached red ruby", narration)
        self.assertNotIn("swallow carrying red ruby", narration)
        self.assertIn("루비", narration)
        for card in narration.split("\n\n"):
            self.assertLessEqual(len(card.replace("**", "")), 30)

    def test_narration_safe_alias_maps_visual_phrases(self):
        self.assertEqual(narration_safe_alias("detached red ruby"), "루비")
        self.assertEqual(narration_safe_alias("swallow carrying red ruby"), "루비")
        self.assertEqual(narration_safe_alias("detached left blue sapphire"), "사파이어")
        self.assertEqual(narration_safe_alias("visible gray lead"), "납")

    def test_happy_prince_scene_two_prompt_forces_removed_ruby_transfer(self):
        scenes = [{
            "scene_number": 2,
            "narration": "왕자는 **결심하고**\n\n루비를 **맡겼어요**",
            "image_prompt": "A mid-shot of The prince statue with a small swallow carefully removing the large red ruby from the sword hilt. [VISUAL_STATE: ruby detached]",
        }]
        blueprint = {"ruleset": "happy_prince", "beats": [{"scene": 2, "event": "remove_ruby"}]}

        enforce_happy_prince_remove_ruby_scene_contract(scenes, "행복한 왕자", blueprint, "ko")
        prompt = scenes[0]["image_prompt"].lower()

        self.assertIn("empty ruby socket", prompt)
        self.assertIn("no ruby on the prince statue, sword, hilt, body, chest, hands, or crown", prompt)
        self.assertIn("swallow", prompt)
        self.assertIn("carrying the detached bright red ruby", prompt)
        self.assertIn("ruby_attached=false", prompt)
        self.assertIn("do not show a ruby still attached", prompt)
        self.assertEqual(scenes[0]["narration"], "왕자는 **결심하고**\n\n루비를 **제비에게 내주었어요**")

    def test_happy_prince_sapphire_transfer_prompts_are_vision_friendly(self):
        scenes = [
            {"scene_number": 4, "narration": "", "image_prompt": "A close-up of the prince and swallow"},
            {"scene_number": 5, "narration": "", "image_prompt": "A mid-shot of the prince and swallow"},
        ]
        blueprint = {"ruleset": "happy_prince", "beats": [
            {"scene": 4, "event": "remove_left_sapphire"},
            {"scene": 5, "event": "remove_right_sapphire"},
        ]}

        enforce_happy_prince_sapphire_transfer_image_prompts(scenes, "행복한 왕자", blueprint)
        scene4 = scenes[0]["image_prompt"].lower()
        scene5 = scenes[1]["image_prompt"].lower()

        for prompt in (scene4, scene5):
            self.assertIn("detached blue sapphire gemstone must be clearly visible", prompt)
            self.assertIn("gemstone must occupy a noticeable portion of the frame", prompt)
            self.assertIn("do not hide the gemstone behind the swallow", prompt)
            self.assertIn("do not crop out the gemstone", prompt)
            self.assertIn("both the swallow and the detached sapphire must be visible", prompt)
            self.assertIn("transfer of the sapphire is visually obvious", prompt)
            self.assertIn("sapphire_transfer_visible=true", prompt)
        self.assertIn("left eye socket", scene4)
        self.assertIn("right blue sapphire is still attached", scene4)
        self.assertIn("frontal close-up", scene5)
        self.assertIn("both eye sockets", scene5)
        self.assertIn("no blue sapphire gemstone is attached", scene5)


if __name__ == "__main__":
    unittest.main()
