"""
Regression tests for recovering a script whose JSON was truncated by max_tokens.

Bug: a 10–11 scene Korean script + character_sheet exceeded max_tokens=3000, so
the model's JSON was cut off mid-object every attempt and failed to parse, failing
the whole job ("Could not parse JSON from LLM output"). max_tokens was raised, and
_try_parse_json now brace-balances a truncated tail so complete scenes survive.
"""
import unittest

from app.services.script_generator import _try_parse_json, _repair_truncated_json


class TestTruncatedJsonRecovery(unittest.TestCase):
    def test_valid_json_unchanged(self):
        raw = '{"title":"x","character_sheet":"y","scenes":[{"scene_number":1,"narration":"n","image_prompt":"i"}]}'
        data = _try_parse_json(raw)
        self.assertIsNotNone(data)
        self.assertEqual(len(data["scenes"]), 1)

    def test_cut_mid_scene_keeps_complete_scenes(self):
        raw = (
            '{"title":"T","character_sheet":"sheet","scenes":['
            '{"scene_number":1,"narration":"a","image_prompt":"p1","visual_tone":"emotional"},'
            '{"scene_number":2,"narration":"b","image_prompt":"p2","visual_tone":"neutral"},'
            '{"scene_number":3,"narration":"c","image_pro'  # cut here
        )
        data = _try_parse_json(raw)
        self.assertIsNotNone(data)
        self.assertEqual(data["title"], "T")
        # The two fully-emitted scenes survive; the partial third is dropped.
        self.assertEqual([s["scene_number"] for s in data["scenes"]], [1, 2])

    def test_trailing_comma_after_last_scene(self):
        raw = (
            '{"title":"x","character_sheet":"y","scenes":['
            '{"scene_number":1,"narration":"n","image_prompt":"i","visual_tone":"emotional"},'  # dangling comma
        )
        data = _try_parse_json(raw)
        self.assertIsNotNone(data)
        self.assertEqual(len(data["scenes"]), 1)

    def test_cut_inside_character_sheet_value_is_unrecoverable(self):
        # If the very value that is required (character_sheet) is itself cut off,
        # there is nothing valid to recover — returning None is correct (the job
        # then retries / fails clearly rather than fabricating data).
        raw = '{"title":"A","character_sheet":"[AS_X]: partial description that was cut'
        self.assertIsNone(_try_parse_json(raw))

    def test_repair_handles_brackets_inside_strings(self):
        # Square brackets that appear INSIDE string values (e.g. [AS_ADULT] labels)
        # must not be mistaken for JSON array delimiters.
        raw = (
            '{"title":"t","character_sheet":"[AS_A]: man [AS_B]: woman","scenes":['
            '{"scene_number":1,"narration":"[hero] speaks","image_prompt":"[AS_A] portrait","visual_tone":"emotional"}'
        )
        data = _try_parse_json(raw)
        self.assertIsNotNone(data)
        self.assertEqual(data["character_sheet"], "[AS_A]: man [AS_B]: woman")
        self.assertEqual(len(data["scenes"]), 1)

    def test_no_json_returns_none(self):
        self.assertIsNone(_try_parse_json("sorry, I cannot help with that"))
        self.assertIsNone(_repair_truncated_json("no braces here"))


if __name__ == "__main__":
    unittest.main()
