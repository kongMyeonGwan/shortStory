import tempfile
import unittest
from pathlib import Path

from app.services.subtitle_preview import build_subtitle_preview
from app.utils.ffmpeg_helpers import (
    SUBTITLE_SINGLE_LINE_FONT_SIZE,
    SubtitleSpec,
    SubtitleValidationError,
    build_subtitle_qa_report,
    build_subtitle_render_plan,
    has_incomplete_korean_ending,
    has_invalid_korean_phrase,
    sanitize_subtitle_card_text,
    sanitize_subtitle_text,
    validate_subtitles_for_render,
    wrap_subtitle_text,
    write_ass_file,
)


class TestSubtitleContract(unittest.TestCase):
    def _dialogue_lines(self, ass_text: str) -> list[str]:
        return [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]

    def test_sanitize_subtitle_text_removes_backticks_and_markdown(self):
        self.assertEqual(
            sanitize_subtitle_text("`**왕자는**` 제비를 불렀습니다."),
            "왕자는 제비를 불렀습니다.",
        )

    def test_sanitize_subtitle_card_text_removes_boundary_punctuation(self):
        self.assertEqual(sanitize_subtitle_card_text("'사람들을"), "사람들을")
        self.assertEqual(sanitize_subtitle_card_text("사람들을'"), "사람들을")
        self.assertEqual(sanitize_subtitle_card_text("'"), "")

    def test_validate_subtitles_rejects_punctuation_only_cards(self):
        report = validate_subtitles_for_render([SubtitleSpec(text="'", start_time=0.0, end_time=1.0)], max_len=18)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Punctuation-only subtitle card", {issue["reason"] for issue in report["issues"]})

    def test_validate_subtitles_rejects_invalid_korean_phrases(self):
        for text in ["눈 가난한", "손 외로운", "입 행복한", "행복해했습니다", "가치 그것을", "것이라고였죠"]:
            with self.subTest(text=text):
                self.assertTrue(has_invalid_korean_phrase(text))
                report = validate_subtitles_for_render([SubtitleSpec(text=text, start_time=0.0, end_time=1.0)], max_len=18)
                self.assertEqual(report["status"], "FAIL")
                self.assertIn("Invalid Korean phrase", {issue["reason"] for issue in report["issues"]})

    def test_validate_subtitles_rejects_incomplete_korean_endings(self):
        for text in ["엄마에게 갔다오", "보았습", "도와주", "사랑했"]:
            with self.subTest(text=text):
                self.assertTrue(has_incomplete_korean_ending(text))
                report = validate_subtitles_for_render([SubtitleSpec(text=text, start_time=0.0, end_time=1.0)], max_len=18)
                self.assertEqual(report["status"], "FAIL")
                self.assertIn("Incomplete Korean ending", {issue["reason"] for issue in report["issues"]})

        for text in ["엄마에게 갔습니다", "엄마에게 갔죠", "엄마에게 갔다왔어요"]:
            with self.subTest(text=text):
                self.assertFalse(has_incomplete_korean_ending(text))

    def test_validate_subtitles_rejects_bad_render_chars(self):
        subtitles = [SubtitleSpec(text="깨진 문자 �", start_time=0.0, end_time=1.0)]

        report = validate_subtitles_for_render(subtitles, max_len=18)

        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["replacement_char_found"], 1)
        self.assertIn("Replacement character found", {issue["reason"] for issue in report["issues"]})

    def test_validate_subtitles_rejects_multiline_and_markdown(self):
        subtitles = [SubtitleSpec(text="**페어 도시로**\n날아갔습니다", start_time=0.0, end_time=1.0)]

        report = validate_subtitles_for_render(subtitles, max_len=18)

        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["markdown_found"], 1)
        self.assertEqual(report["multiline_found"], 1)

    def test_validate_subtitles_rejects_visual_width_overflow(self):
        subtitles = [SubtitleSpec(text="성 안에서만 삶을 보았습니다", start_time=0.0, end_time=1.0)]

        report = validate_subtitles_for_render(subtitles, max_len=20, safe_width_px=840)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Subtitle too wide for one-line render", {issue["reason"] for issue in report["issues"]})
        width_issue = next(issue for issue in report["issues"] if issue["reason"] == "Subtitle too wide for one-line render")
        self.assertGreater(width_issue["estimated_width_px"], width_issue["safe_width_px"])


        subtitles = [SubtitleSpec(text="페어 도시로", start_time=0.0, end_time=1.0)]

        report = build_subtitle_qa_report(subtitles, max_len=18, ass_path="a.ass", mp4_path="v.mp4")

        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["sheets_status"], "subtitle_qa_passed")
        self.assertEqual(report["ass_path"], "a.ass")
        self.assertEqual(report["mp4_path"], "v.mp4")
        self.assertEqual(report["total_cards"], 1)

    def test_subtitle_validation_error_message_contract(self):
        report = validate_subtitles_for_render(
            [SubtitleSpec(text="□", start_time=0.0, end_time=1.0)],
            max_len=18,
        )

        with self.assertRaisesRegex(SubtitleValidationError, "^Subtitle Validation Failed"):
            raise SubtitleValidationError(report["issues"])

    def test_wrap_subtitle_text_removes_all_markdown_markers(self):
        wrapped = wrap_subtitle_text("**강조** *별표* __밑줄__ _기울임_")

        self.assertEqual(wrapped, "강조 별표 밑줄 기울임")
        self.assertNotIn("**", wrapped)
        self.assertNotIn("*", wrapped)
        self.assertNotIn("__", wrapped)
        self.assertNotIn("_", wrapped)

    def test_write_ass_file_final_dialogue_never_exposes_markdown_markers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "markdown.ass"
            write_ass_file(
                subtitles=[
                    SubtitleSpec(
                        text="**강조** *별표* __밑줄__ _기울임_",
                        start_time=0.0,
                        end_time=1.0,
                    )
                ],
                visual_tone="neutral",
                output_path=output_path,
            )
            ass_text = output_path.read_text(encoding="utf-8")

        dialogue_lines = self._dialogue_lines(ass_text)
        self.assertEqual(len(dialogue_lines), 1)
        dialogue = dialogue_lines[0]
        self.assertNotIn("**", dialogue)
        self.assertNotIn("*", dialogue)
        self.assertNotIn("__", dialogue)
        self.assertNotIn("_", dialogue)

    def test_wrap_subtitle_text_never_outputs_ass_newline(self):
        samples = [
            "첫 줄\n둘째 줄",
            "첫 줄\\n둘째 줄",
            "첫 줄\\N둘째 줄",
            "첫 줄\r\n둘째 줄",
        ]

        for sample in samples:
            wrapped = wrap_subtitle_text(sample)
            self.assertNotIn("\\N", wrapped, sample)
            self.assertNotIn("\n", wrapped, sample)
            self.assertNotIn("\r", wrapped, sample)

    def test_wrap_subtitle_text_remains_last_safety_guard_for_bad_input(self):
        wrapped = wrap_subtitle_text("**페어 도시로\\N날아갔습니다**")

        self.assertEqual(wrapped, "페어 도시로 날아갔습니다")
        self.assertNotIn("\\N", wrapped)
        self.assertNotIn("**", wrapped)

    def test_build_subtitle_render_plan_is_always_single_line(self):
        plan = build_subtitle_render_plan("페어 도시로 날아갔습니다", safe_width=880)

        self.assertEqual(plan["line_count"], 1)
        self.assertEqual(len(plan["lines"]), 1)
        self.assertEqual(plan["lines"], [plan["wrapped"]])
        self.assertNotIn("\\N", plan["wrapped"])
        self.assertNotIn("\\N", plan["ass_text"])

    def test_render_plan_does_not_shrink_font_to_fit_long_text(self):
        plan = build_subtitle_render_plan(
            "이 문장은 카드 스플릿이 필요한 매우 긴 한국어 자막 문장입니다",
            safe_width=880,
        )

        self.assertEqual(plan["line_count"], 1)
        self.assertEqual(plan["font_size"], SUBTITLE_SINGLE_LINE_FONT_SIZE)

    def test_preview_ass_text_matches_write_ass_file_dialogue_text_single_line_contract(self):
        text = "페어 도시로 날아갔습니다"
        preview = build_subtitle_preview(text)

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "preview_parity.ass"
            write_ass_file(
                subtitles=[SubtitleSpec(text=text, start_time=0.0, end_time=1.0)],
                visual_tone="neutral",
                output_path=output_path,
                width=1080,
                height=1920,
                subtitle_y_ratio=0.75,
                safe_width_ratio=0.84,
                margin_l=100,
                margin_r=100,
            )
            ass_text = output_path.read_text(encoding="utf-8")

        dialogue_lines = self._dialogue_lines(ass_text)
        self.assertEqual(len(dialogue_lines), 1)
        self.assertIn(preview["wrapped"].split()[0], dialogue_lines[0])
        self.assertIn(preview["wrapped"].split()[-1], dialogue_lines[0])
        self.assertEqual(preview["line_count"], 1)
        self.assertNotIn("\\N", preview["ass_text"])
        self.assertNotIn("\\N", dialogue_lines[0])

    def test_preview_uses_same_render_plan_contract_as_ass_generation(self):
        text = "페어 도시로 날아갔습니다"
        safe_width = 880

        preview = build_subtitle_preview(text)
        plan = build_subtitle_render_plan(text, safe_width=safe_width)

        self.assertEqual(preview["wrapped"], plan["wrapped"])
        self.assertEqual(preview["lines"], plan["lines"])
        self.assertEqual(preview["line_count"], plan["line_count"])
        self.assertEqual(preview["ass_text"], plan["ass_text"])

    def test_write_ass_file_highlights_only_one_core_keyword(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "highlight.ass"
            write_ass_file(
                subtitles=[SubtitleSpec(text="그제야 행복과 사랑을 알았어요", start_time=0.0, end_time=1.0)],
                visual_tone="neutral",
                output_path=output_path,
            )
            ass_text = output_path.read_text(encoding="utf-8-sig")

        dialogue = self._dialogue_lines(ass_text)[0]
        self.assertIn("{\\c&H0000D4FF&}행복{\\c&HFFFFFF&}", dialogue)
        self.assertNotIn("{\\c&H0000D4FF&}사랑", dialogue)
        self.assertIn("{\\q2\\fs114}", dialogue)

    def test_write_ass_file_highlights_one_accent_per_card(self):
        # Reference style (sureVideo): every card gets exactly one yellow accent —
        # a curated core keyword when present, otherwise the card's key word.
        samples = [
            ("사랑을 배웠어요", "사랑"),      # curated keyword wins
            ("용기를 냈어요", "용기"),        # curated keyword wins
            ("행복한 왕자는", None),          # no keyword -> auto target (some word)
            ("천국에서", None),               # no keyword -> auto target
        ]
        for text, expected in samples:
            with tempfile.TemporaryDirectory() as tmpdir:
                output_path = Path(tmpdir) / "auto_highlight.ass"
                write_ass_file(
                    subtitles=[SubtitleSpec(text=text, start_time=0.0, end_time=1.0)],
                    visual_tone="neutral",
                    output_path=output_path,
                )
                ass_text = output_path.read_text(encoding="utf-8-sig")

            dialogue = self._dialogue_lines(ass_text)[0]
            # Exactly one accent span on this card.
            self.assertEqual(dialogue.count("{\\c&H0000D4FF&}"), 1)
            if expected:
                self.assertIn(f"{{\\c&H0000D4FF&}}{expected}{{\\c&HFFFFFF&}}", dialogue)

    def test_write_ass_file_accents_every_card(self):
        # No per-scene cap: each card carries its own accent.
        subs = [
            SubtitleSpec(text="사랑", start_time=0.0, end_time=1.0),
            SubtitleSpec(text="용기", start_time=1.0, end_time=2.0),
            SubtitleSpec(text="희생", start_time=2.0, end_time=3.0),
            SubtitleSpec(text="우정", start_time=3.0, end_time=4.0),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "cap.ass"
            write_ass_file(subtitles=subs, visual_tone="neutral", output_path=output_path)
            ass_text = output_path.read_text(encoding="utf-8-sig")
        highlighted_cards = sum(
            1 for d in self._dialogue_lines(ass_text) if "{\\c&H0000D4FF&}" in d
        )
        self.assertEqual(highlighted_cards, 4)  # all four cards accented

    def test_write_ass_file_outputs_one_dialogue_per_subtitle_card(self):
        subtitles = [
            SubtitleSpec(text="페어 도시로", start_time=0.0, end_time=0.7),
            SubtitleSpec(text="날아갔습니다", start_time=0.7, end_time=1.4),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "cards.ass"
            write_ass_file(subtitles=subtitles, visual_tone="neutral", output_path=output_path)
            ass_text = output_path.read_text(encoding="utf-8")

        dialogue_lines = self._dialogue_lines(ass_text)
        self.assertEqual(len(dialogue_lines), len(subtitles))
        for line in dialogue_lines:
            self.assertNotIn("\\N", line)

    def _default_style_fields(self, ass_text: str) -> dict[str, str]:
        format_line = next(line for line in ass_text.splitlines() if line.startswith("Format: Name,"))
        style_line = next(line for line in ass_text.splitlines() if line.startswith("Style: Default"))
        keys = [part.strip() for part in format_line.removeprefix("Format:").split(",")]
        values = [part.strip() for part in style_line.removeprefix("Style:").split(",")]
        return dict(zip(keys, values))

    def test_ass_uses_outline_style_no_opaque_box(self):
        # The ASS carries white text with a thin OUTLINE only (BorderStyle=1) — no
        # ASS box. The translucent caption box is drawn separately with ffmpeg
        # drawbox (libass renders the BorderStyle=3 box opaque regardless of alpha).
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "single_box.ass"
            write_ass_file(
                subtitles=[
                    SubtitleSpec(text="페어 도시로", start_time=0.0, end_time=0.7),
                    SubtitleSpec(text="날아갔습니다", start_time=0.7, end_time=1.4),
                ],
                visual_tone="neutral",
                output_path=output_path,
            )
            ass_text = output_path.read_text(encoding="utf-8-sig")

        style_lines = [line for line in ass_text.splitlines() if line.startswith("Style: Default")]
        dialogue_lines = self._dialogue_lines(ass_text)
        fields = self._default_style_fields(ass_text)

        self.assertEqual(len(style_lines), 1)
        self.assertEqual(fields["BorderStyle"], "1")             # outline, not box
        self.assertEqual(fields["PrimaryColour"], "&H00FFFFFF")  # white text
        # No leftover inline box-alpha tag (that path was replaced by drawbox).
        for dialogue in dialogue_lines:
            self.assertNotIn("\\4a", dialogue)
            self.assertNotIn("\\N", dialogue)

    def test_drawbox_filters_are_translucent_and_per_card(self):
        # The translucent box comes from build_subtitle_box_filters: one drawbox per
        # card, time-gated, semi-transparent black.
        from app.utils.ffmpeg_helpers import build_subtitle_box_filters
        subs = [
            SubtitleSpec(text="페어 도시로", start_time=0.0, end_time=0.7),
            SubtitleSpec(text="날아갔습니다", start_time=0.7, end_time=1.4),
        ]
        chain = build_subtitle_box_filters(subs, width=1080, height=1920, box_opacity=0.62)
        self.assertEqual(chain.count("drawbox="), 2)      # one box per card
        self.assertIn("black@0.62", chain)                 # translucent, not opaque
        self.assertIn("between(t,0.000,0.700)", chain)     # gated to card 1's time
        self.assertIn("between(t,0.700,1.400)", chain)     # gated to card 2's time

    def test_ass_uses_malgun_gothic_before_batang_ttc_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "font.ass"
            write_ass_file(
                subtitles=[SubtitleSpec(text="한글 정상 출력", start_time=0.0, end_time=1.0)],
                visual_tone="neutral",
                output_path=output_path,
            )
            ass_text = output_path.read_text(encoding="utf-8-sig")

        fields = self._default_style_fields(ass_text)
        self.assertEqual(fields["Fontname"], "Malgun Gothic")
        self.assertNotEqual(fields["Fontname"], "Batang")

    def test_write_ass_file_saves_utf8_bom_and_preserves_dialogue_korean(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "encoding.ass"
            write_ass_file(
                subtitles=[SubtitleSpec(text="한글 정상 출력", start_time=0.0, end_time=1.0)],
                visual_tone="neutral",
                output_path=output_path,
            )
            raw = output_path.read_bytes()
            ass_text = raw.decode("utf-8-sig")

        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        dialogue = self._dialogue_lines(ass_text)[0]
        self.assertIn("한글", dialogue)
        self.assertIn("정상", dialogue)
        self.assertIn("출력", dialogue)
        self.assertNotIn("?", dialogue)
        self.assertNotIn("�", dialogue)


if __name__ == "__main__":
    unittest.main()
