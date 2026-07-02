import unittest

from app.services.pipeline import _split_text_into_phrases


class TestSubtitleSplitting(unittest.TestCase):
    def test_hook_scene_splitting(self):
        text = "그는 사랑 때문에 죽었습니다.\n\n그런데 그녀는 그의 연인이 아니었습니다.\n\n왜 그는 모든 것을 포기했을까요?"
        phrases = _split_text_into_phrases(text, max_len=25)

        self.assertEqual(len(phrases), 3)
        self.assertEqual(phrases[0], "그는 사랑 때문에 죽었습니다.")
        self.assertEqual(phrases[1], "그런데 그녀는 그의 연인이 아니었습니다.")
        self.assertEqual(phrases[2], "왜 그는 모든 것을 포기했을까요?")

    def test_normal_scene_splitting_uses_normal_policy(self):
        text = "그는 사랑 때문에 죽었습니다.\n\n그런데 그녀는 그의 연인이 아니었습니다.\n\n왜 그는 모든 것을 포기했을까요?"
        phrases = _split_text_into_phrases(text, max_len=18)

        for phrase in phrases:
            self.assertLessEqual(len(phrase.replace("**", "")), 18, phrase)

    def test_wrap_subtitle_text(self):
        from app.utils.ffmpeg_helpers import wrap_subtitle_text

        self.assertEqual(wrap_subtitle_text("그런데 도시를 내려다봤죠", max_chars=10), "그런데 도시를 내려다봤죠")
        self.assertEqual(wrap_subtitle_text("그런데 도시를\n내려다 봤죠", max_chars=10), "그런데 도시를 내려다 봤죠")
        self.assertEqual(wrap_subtitle_text("그런데 **도시를** 내려다봤죠", max_chars=10), "그런데 도시를 내려다봤죠")

    def test_single_line_and_semantic_card_split_rules(self):
        from app.utils.ffmpeg_helpers import wrap_subtitle_text

        text_19 = "그녀는 그의 연인이 아니었습니다."
        self.assertEqual(wrap_subtitle_text(text_19, max_chars=20), text_19)

        text_24 = "모든 갈매기들은 먹이를 찾으며 날아갔습니다."
        phrases = _split_text_into_phrases(text_24, max_len=18)
        self.assertEqual(phrases, ["모든 갈매기들은 먹이를", "찾으며 날아갔습니다."])

        text_eng_30 = "This is a short English sentence"
        self.assertEqual(wrap_subtitle_text(text_eng_30, max_chars=34), text_eng_30)

    def test_wrap_subtitle_avoids_standalone_connector_line(self):
        phrases = _split_text_into_phrases("그런데 도시를 내려다봤죠", max_len=18)

        self.assertEqual(phrases, ["그런데 도시를", "내려다봤죠"])
        self.assertNotIn("그런데", phrases)

    def test_wrap_subtitle_uses_clean_text_for_semantics_but_removes_styling(self):
        from app.utils.ffmpeg_helpers import wrap_subtitle_text

        wrapped = wrap_subtitle_text("그런데 **도시를** 내려다봤죠", max_chars=10)
        self.assertEqual(wrapped, "그런데 도시를 내려다봤죠")
        self.assertNotIn("**", wrapped)

    def test_wrap_subtitle_avoids_connector_line_with_styled_object(self):
        from app.utils.ffmpeg_helpers import wrap_subtitle_text

        wrapped = wrap_subtitle_text("**그런데** 도시를 내려다봤죠", max_chars=10)
        self.assertEqual(wrapped, "그런데 도시를 내려다봤죠")
        self.assertNotIn("**", wrapped)

    def test_card_split_allows_terminal_predicate_single_word_card(self):
        phrases = _split_text_into_phrases("왕자는 보석을 나누어주었어요", max_len=18)
        self.assertEqual(phrases, ["왕자는 보석을", "나누어주었어요"])

    def test_card_split_prefers_object_particle_boundary(self):
        phrases = _split_text_into_phrases("왕자는 모든 보석을 나누어주었어요", max_len=18)
        self.assertEqual(phrases, ["왕자는 모든 보석을", "나누어주었어요"])

    def test_card_split_preserves_dependent_phrase_before_predicate(self):
        phrases = _split_text_into_phrases("그는 모든 것을 나누어주기로 결심했어요", max_len=18)
        self.assertEqual(phrases, ["그는", "모든 것을 나누어주기로", "결심했어요"])

    def test_wrap_subtitle_never_generates_ass_newline(self):
        from app.utils.ffmpeg_helpers import wrap_subtitle_text

        samples = [
            "황금과 보석을 모두 나누어주기로 결심했어요",
            "행복한 왕자는 가난한 사람들을 돕기 시작했습니다",
            "아주아주아주아주아주아주아주아주아주긴단어",
        ]

        for sample in samples:
            wrapped = wrap_subtitle_text(sample, max_chars=8)
            self.assertEqual(wrapped.count("\\N"), 0, sample)
            self.assertEqual(len(wrapped.split("\\N")), 1, sample)

    def test_subtitle_text_finds_semantic_wrap_split(self):
        from app.utils.subtitle_text import find_best_semantic_wrap_split

        words = "그런데 도시를 내려다봤죠".split()
        self.assertEqual(find_best_semantic_wrap_split(words, max_chars=10), 2)

    def test_repair_narration_to_cards_conjunction(self):
        from app.services.script_generator import _repair_narration_to_cards

        narration = "왕자의 눈물은 그런데 그는 금과 보석을 왜 주었을까요?"
        res = _repair_narration_to_cards(narration, min_cards=3, max_cards=3, language="ko", max_card_len=20)
        cards = res.split("\n\n")

        for card in cards:
            clean_card = card.replace("**", "").strip()
            self.assertFalse(clean_card.endswith("그런데"), f"Card '{card}' ended with a conjunction")

    def test_korean_split_preserves_sov_order_for_decision_phrase(self):
        text = "황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=18)
        self.assertEqual(phrases, ["황금과 보석을", "모두 나누어주기로", "결심했어요"])

    def test_korean_split_prefers_semantic_unit_under_normal_scene_policy(self):
        text = "황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=18)
        self.assertEqual(phrases, ["황금과 보석을", "모두 나누어주기로", "결심했어요"])

    def test_repair_narration_preserves_korean_sov_order(self):
        from app.services.script_generator import _repair_narration_to_cards

        narration = "황금과 보석을 모두 나누어주기로 결심했어요"
        repaired = _repair_narration_to_cards(narration, min_cards=3, max_cards=3, language="ko", max_card_len=12)
        self.assertEqual(repaired.split("\n\n"), ["황금과 보석을", "모두 나누어주기로", "결심했어요"])

    def test_scene_subtitle_card_limit_uses_hook_and_normal_policy(self):
        from app.services.pipeline import _get_subtitle_card_max_len

        self.assertEqual(_get_subtitle_card_max_len(scene_number=1, is_cjk=True), 9)
        self.assertEqual(_get_subtitle_card_max_len(scene_number=2, is_cjk=True), 9)
        self.assertEqual(_get_subtitle_card_max_len(scene_number=2, is_cjk=False), 22)

    def test_newline_input_becomes_separate_one_line_cards(self):
        phrases = _split_text_into_phrases("페어 도시로\n날아갔습니다", max_len=18)

        self.assertEqual(phrases, ["페어 도시로", "날아갔습니다"])
        for phrase in phrases:
            self.assertNotIn("\n", phrase)
            self.assertNotIn("\\N", phrase)

    def test_long_korean_sentence_splits_into_one_line_cards(self):
        phrases = _split_text_into_phrases("왕자는 가난한 사람들을 돕기 위해 제비를 불렀습니다", max_len=18)

        self.assertGreater(len(phrases), 1)
        for phrase in phrases:
            self.assertLessEqual(len(phrase), 18)
            self.assertNotIn("\n", phrase)
            self.assertNotIn("\\N", phrase)


        phrases = _split_text_into_phrases("페어 도시로 날아갔습니다", max_len=18)
        self.assertEqual(phrases, ["페어 도시로", "날아갔습니다"])

    def test_hook_scene_allows_20_to_25_character_card_without_split(self):
        text = "그런데 그녀는 그의 연인이 아니었습니다."
        phrases = _split_text_into_phrases(text, max_len=25)
        self.assertEqual(phrases, [text])

    def test_normal_scene_uses_15_to_18_character_policy(self):
        text = "황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=18)

        for phrase in phrases:
            self.assertLessEqual(len(phrase.replace("**", "")), 18)
        self.assertEqual(phrases, ["황금과 보석을", "모두 나누어주기로", "결심했어요"])

    def test_card_split_preserves_p1_terminal_predicate_and_semantic_unit_policy(self):
        text = "황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=18)

        self.assertEqual(phrases, ["황금과 보석을", "모두 나누어주기로", "결심했어요"])
        self.assertNotEqual(phrases, ["황금과 보석을 모두", "나누어주기로 결심했어요"])

    def test_card_split_does_not_create_standalone_connector_card(self):
        text = "왕자의 눈물은 그런데 그는 금과 보석을 왜 주었을까요?"
        phrases = _split_text_into_phrases(text, max_len=18)

        self.assertTrue(phrases)
        for phrase in phrases:
            self.assertNotEqual(phrase.replace("**", "").strip(), "그런데")

    def test_card_split_does_not_separate_korean_object_from_particle(self):
        text = "왕자는 황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=18)

        joined_with_boundaries = "|".join(phrases)
        self.assertNotIn("보석|을", joined_with_boundaries)
        self.assertNotIn("황금과 보석|을", joined_with_boundaries)
        self.assertIn("황금과 보석을", phrases)

    def test_card_split_does_not_separate_korean_subject_from_particle(self):
        text = "작은 제비는 왕자의 부탁을 끝까지 들어주었습니다"
        phrases = _split_text_into_phrases(text, max_len=18)

        joined_with_boundaries = "|".join(phrases)
        self.assertNotIn("제비|는", joined_with_boundaries)
        self.assertNotIn("부탁|을", joined_with_boundaries)
        self.assertTrue(any("제비는" in phrase for phrase in phrases))
        self.assertTrue(any("부탁을" in phrase for phrase in phrases))

    def test_card_split_preserves_natural_units_even_when_preview_usage_is_high(self):
        from app.services.subtitle_preview import build_subtitle_preview

        text = "작은 제비는 왕자의 부탁을 끝까지 들어주었습니다"
        phrases = _split_text_into_phrases(text, max_len=18)

        self.assertEqual(phrases, ["작은 제비는", "왕자의 부탁을", "끝까지 들어주었습니다"])
        self.assertTrue(any(build_subtitle_preview(phrase)["usage_percent"] >= 100.0 for phrase in phrases))

    def test_wrap_subtitle_text_no_longer_generates_ass_newline(self):
        from app.utils.ffmpeg_helpers import wrap_subtitle_text

        wrapped = wrap_subtitle_text("그런데 도시를 내려다봤죠", max_chars=10)

        self.assertEqual(wrapped, "그런데 도시를 내려다봤죠")
        self.assertNotIn("\\N", wrapped)


if __name__ == "__main__":
    unittest.main()
