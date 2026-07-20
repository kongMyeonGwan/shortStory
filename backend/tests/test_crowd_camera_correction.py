"""
Regression tests for crowd/army/fleet camera correction.

Bug: 이순신 battle scenes rendered only ONE soldier and ONE ship even though the
prompt said "Thirteen panokseons ... countless Japanese sails". Cause: the same
draft prompt also carried a "close-up shot" camera instruction, which forces a
tight single-subject frame that physically cannot hold a crowd/fleet. The image
layer now detects crowd scenes and injects a wide-shot contract that overrides the
close-up wording and demands multiple figures/vessels.
"""
import unittest

from app.services.image_generator import (
    _mentions_crowd,
    _prompt_has_closeup,
)


class TestCrowdDetection(unittest.TestCase):
    def test_english_army_and_fleet_markers(self):
        self.assertTrue(_mentions_crowd("Thirteen panokseons line the strait, Japanese warships"))
        self.assertTrue(_mentions_crowd("soldiers charge across the field"))
        self.assertTrue(_mentions_crowd("a fleet of ships"))

    def test_korean_markers(self):
        self.assertTrue(_mentions_crowd("병사들이 노를 젓고 함대가 다가온다"))
        self.assertTrue(_mentions_crowd("왜군 함선이 몰려온다"))

    def test_solo_scene_is_not_a_crowd(self):
        self.assertFalse(_mentions_crowd("a quiet bedroom, the man holds the baby"))
        self.assertFalse(_mentions_crowd("an old woman sits on a sofa"))


class TestCloseupDetection(unittest.TestCase):
    def test_detects_closeup_variants(self):
        self.assertTrue(_prompt_has_closeup("A close-up shot of the strait"))
        self.assertTrue(_prompt_has_closeup("extreme close up of his face"))
        self.assertTrue(_prompt_has_closeup("얼굴 클로즈업"))

    def test_wide_shot_is_not_closeup(self):
        self.assertFalse(_prompt_has_closeup("A wide establishing shot of the battlefield"))
        self.assertFalse(_prompt_has_closeup("bird's-eye view of the fleet"))


class TestCrowdContractInPrompt(unittest.IsolatedAsyncioTestCase):
    async def test_crowd_scene_injects_wide_shot_contract_over_closeup(self):
        import tempfile
        from pathlib import Path
        from app.models import ScriptScene
        import app.services.image_generator as ig

        captured = {}

        class FakeImages:
            async def generate(self, **kw):
                captured["prompt"] = kw["prompt"]
                raise RuntimeError("stop-after-capture")

        original = ig.client.images
        ig.client.images = FakeImages()
        try:
            scene = ScriptScene(
                scene_number=7,
                narration="이순신",
                image_prompt=(
                    "A close-up shot of the strait. Thirteen panokseons line it, "
                    "countless Japanese warships beyond. "
                    "[CHARACTERS_IN_SCENE: AS_YI — 50s admiral, AS_SOLDIERS — many navy, "
                    "AS_FLEET — enemy warships] [VISUAL_STATE: 13 ships]"
                ),
                visual_tone="emotional",
            )
            sheet = "[AS_YI]: admiral. [AS_SOLDIERS]: many soldiers. [AS_FLEET]: enemy fleet."
            try:
                await ig.generate_single_image(
                    scene, Path(tempfile.gettempdir()) / "x.png",
                    character_sheet=sheet, visual_style="netflix_fantasy",
                )
            except RuntimeError as e:
                if "stop-after-capture" not in str(e):
                    raise
        finally:
            ig.client.images = original

        prompt = captured.get("prompt", "")
        self.assertIn("WIDE", prompt)
        self.assertIn("MULTIPLE separate vessels", prompt)
        # the close-up override kicks in because the draft had "close-up"
        self.assertIn("Override any", prompt)

    async def test_solo_scene_gets_no_crowd_contract(self):
        import tempfile
        from pathlib import Path
        from app.models import ScriptScene
        import app.services.image_generator as ig

        captured = {}

        class FakeImages:
            async def generate(self, **kw):
                captured["prompt"] = kw["prompt"]
                raise RuntimeError("stop-after-capture")

        original = ig.client.images
        ig.client.images = FakeImages()
        try:
            scene = ScriptScene(
                scene_number=1,
                narration="아기를 안는다",
                image_prompt=(
                    "A close-up of a quiet bedroom, the father holds his baby. "
                    "[CHARACTERS_IN_SCENE: AS_DAD — 30s man] [VISUAL_STATE: bedroom]"
                ),
                visual_tone="emotional",
            )
            sheet = "[AS_DAD]: 30s man, black hair."
            try:
                await ig.generate_single_image(
                    scene, Path(tempfile.gettempdir()) / "y.png",
                    character_sheet=sheet, visual_style="netflix_fantasy",
                )
            except RuntimeError as e:
                if "stop-after-capture" not in str(e):
                    raise
        finally:
            ig.client.images = original

        prompt = captured.get("prompt", "")
        # A solo bedroom scene must NOT get the crowd/fleet contract.
        self.assertNotIn("MULTIPLE separate vessels", prompt)


if __name__ == "__main__":
    unittest.main()
