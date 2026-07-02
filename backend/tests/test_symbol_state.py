import unittest

from app.models import Script, ScriptScene
from app.services.story_continuity import build_scene_continuity_prompt, build_symbol_state_timeline_artifact, build_story_state_timeline_artifact, build_story_state_trace


class TestSymbolState(unittest.TestCase):
    def _script(self, scenes):
        return Script(title="행복한 왕자", character_sheet="Happy Prince and swallow", scenes=scenes)

    def test_symbol_state_progresses_from_events(self):
        trace = build_story_state_trace(self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="왕자는 왼쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="left sapphire removed [VISUAL_STATE: left sapphire removed]"),
            ScriptScene(scene_number=3, narration="황금 조각을 떼어 가난한 사람들에게 나누었습니다", image_prompt="gold leaf removed [VISUAL_STATE: gold leaf removed for poor people]"),
        ]), topic="행복한 왕자")
        symbol_state = trace["final_state"]["symbol_state"]
        self.assertEqual(symbol_state["ruby"], "sacrifice_beginning")
        self.assertEqual(symbol_state["left_sapphire"], "deep_sacrifice")
        self.assertEqual(symbol_state["gold_leaf"], "self_giving")

    def test_symbol_timeline_projection_and_prompt(self):
        trace = build_story_state_trace(self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ]), topic="행복한 왕자")
        timeline = build_story_state_timeline_artifact(trace)
        symbol_timeline = build_symbol_state_timeline_artifact(trace)
        prompt = build_scene_continuity_prompt(1, trace)
        self.assertEqual(symbol_timeline["scene_01"]["symbol_state"]["ruby"], "sacrifice_beginning")
        self.assertNotIn("symbol_state", timeline["scene_01"]["flat_state"])
        self.assertIn("Ruby symbolizes", prompt)


if __name__ == "__main__":
    unittest.main()
