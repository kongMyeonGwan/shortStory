"""
Regression tests for multi-character scene handling in image generation.

Bug: a scene with two distinct characters (e.g. mother + adult son) was reduced
to only the FIRST character, and the prompt then said "Show ONLY this character",
so the image model dropped everyone else — a man turned into just the woman in a
two-person frame. These tests lock in that every tagged person is preserved.
"""
import unittest

from app.services.image_generator import (
    _extract_scene_meta_tags,
    _extract_life_stage_description,
    _split_characters_in_scene,
    _stage_key_from_segment,
)

# Aging-labelled sheet for the SON plus a separate label for the MOTHER.
SHEET = (
    "[AS_CHILD]: a little boy. "
    "[AS_YOUNG_ADULT]: 30s man, disheveled black hair, gray pajamas. "
    "[AS_ADULT]: grown adult man. "
    "[AS_OLD_MOTHER]: 70s woman, graying bob, beige cardigan."
)

SOLO_PROMPT = (
    "story. [CHARACTERS_IN_SCENE: AS_YOUNG_ADULT - 30s [AS_ADULT], "
    "disheveled black hair [AS_ADULT], gray pajamas [AS_ADULT]] "
    "[VISUAL_STATE: bedroom]"
)

MULTI_PROMPT = (
    "story. [CHARACTERS_IN_SCENE: AS_OLD_MOTHER - 70s [AS_ADULT], "
    "short graying bob [AS_ADULT], beige cardigan [AS_ADULT], "
    "AS_YOUNG_ADULT - 30s [AS_ADULT], disheveled black hair [AS_ADULT], "
    "gray pajamas [AS_ADULT]] [VISUAL_STATE: living room]"
)


class TestSplitCharactersInScene(unittest.TestCase):
    def _tag(self, prompt: str) -> str:
        _, chars, _ = _extract_scene_meta_tags(prompt)
        return chars

    def test_solo_scene_is_one_person(self):
        self.assertEqual(len(_split_characters_in_scene(self._tag(SOLO_PROMPT))), 1)

    def test_multi_scene_detects_both_people(self):
        segments = _split_characters_in_scene(self._tag(MULTI_PROMPT))
        self.assertEqual(len(segments), 2)
        self.assertTrue(segments[0].startswith("AS_OLD_MOTHER"))
        self.assertTrue(segments[1].startswith("AS_YOUNG_ADULT"))

    def test_embedded_as_adult_markers_are_not_new_people(self):
        # The description embeds "[AS_ADULT]" as an age hint many times; those must
        # NOT be counted as separate characters (they lack a following dash).
        segments = _split_characters_in_scene(self._tag(MULTI_PROMPT))
        self.assertEqual(len(segments), 2)

    def test_empty_label_returns_empty(self):
        self.assertEqual(_split_characters_in_scene(""), [])

    def test_dashless_comma_label_list_splits_into_people(self):
        # The model sometimes emits a bare "AS_A, AS_B, AS_C" list with no dash and
        # no appearance (real 이순신 case). Each label must become its own person so
        # soldiers/enemy forces aren't collapsed into just the hero.
        segments = _split_characters_in_scene("AS_ISUNSHIN, AS_SOLDIERS, AS_JAPANESE_SHIPS")
        self.assertEqual(segments, ["AS_ISUNSHIN", "AS_SOLDIERS", "AS_JAPANESE_SHIPS"])

    def test_bracketed_dashless_list_splits(self):
        self.assertEqual(
            _split_characters_in_scene("[AS_A], [AS_B], [AS_C]"),
            ["[AS_A]", "[AS_B]", "[AS_C]"],
        )

    def test_single_character_with_inner_comma_not_split(self):
        # A lone character whose appearance contains commas must NOT be split on
        # those internal commas.
        segments = _split_characters_in_scene(
            "AS_YI — a 50s admiral, wearing dark armor, holding a sword"
        )
        self.assertEqual(len(segments), 1)


class TestStageKeyFromSegment(unittest.TestCase):
    def test_leading_header_token(self):
        self.assertEqual(_stage_key_from_segment("AS_OLD_MOTHER - 70s woman"), "AS_OLD_MOTHER")

    def test_bracketed_header_token(self):
        self.assertEqual(_stage_key_from_segment("[AS_YOUNG_ADULT] - 30s man"), "AS_YOUNG_ADULT")


class TestExtractLifeStageDescription(unittest.TestCase):
    def _tag(self, prompt: str) -> str:
        _, chars, _ = _extract_scene_meta_tags(prompt)
        return chars

    def test_solo_scene_returns_son_only(self):
        desc = _extract_life_stage_description(SHEET, self._tag(SOLO_PROMPT))
        self.assertEqual(desc, "30s man, disheveled black hair, gray pajamas")

    def test_multi_scene_returns_both_characters(self):
        desc = _extract_life_stage_description(SHEET, self._tag(MULTI_PROMPT))
        # Both the woman (mother) and the man (son) must survive.
        self.assertIn("70s woman", desc)
        self.assertIn("graying bob", desc)
        self.assertIn("30s man", desc)
        # The two people are separated, not merged into one.
        self.assertIn(";", desc)

    def test_missing_sheet_entry_falls_back_to_tag_appearance(self):
        # If the sheet has no matching label, the person is still kept via the tag.
        sheet_missing_mother = "[AS_YOUNG_ADULT]: 30s man, black hair."
        desc = _extract_life_stage_description(sheet_missing_mother, self._tag(MULTI_PROMPT))
        self.assertIn("30s man", desc)
        # mother kept via inline tag appearance rather than dropped
        self.assertIn("AS_OLD_MOTHER", desc)

    def test_no_labels_returns_none(self):
        self.assertIsNone(_extract_life_stage_description("plain sheet, no labels", "AS_ADULT - man"))


if __name__ == "__main__":
    unittest.main()
