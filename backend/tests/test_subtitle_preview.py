import re
import tempfile
import unittest
from pathlib import Path

from app.utils.ffmpeg_helpers import SubtitleSpec


class TestSubtitleLayoutCalculations(unittest.TestCase):
    def _dialogue_visible_text(self, dialogue: str) -> str:
        return re.sub(r"\{[^}]+\}", "", dialogue)

    def _dialogue_lines(self, ass_text: str) -> list[str]:
        return [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]

    def test_calculate_subtitle_safe_width_uses_margin_and_ratio(self):
        from app.utils.ffmpeg_helpers import calculate_subtitle_safe_width

        safe_width = calculate_subtitle_safe_width(
            video_width=1080,
            safe_width_ratio=0.84,
            margin_l=100,
            margin_r=100,
        )

        self.assertEqual(safe_width, 880)

    def test_calculate_cjk_max_chars_from_safe_width_and_font_size(self):
        from app.utils.ffmpeg_helpers import calculate_cjk_max_chars

        max_chars = calculate_cjk_max_chars(safe_width=880, font_size=98)

        self.assertEqual(max_chars, 8)

    def test_calculate_cjk_max_chars_uses_double_line_font_defensively(self):
        from app.utils.ffmpeg_helpers import calculate_cjk_max_chars

        max_chars = calculate_cjk_max_chars(safe_width=880, font_size=92)

        self.assertEqual(max_chars, 8)

    def test_calculate_subtitle_margin_v_uses_y_ratio(self):
        from app.utils.ffmpeg_helpers import calculate_subtitle_margin_v

        self.assertEqual(calculate_subtitle_margin_v(height=1920, subtitle_y_ratio=0.75), 480)
        self.assertEqual(calculate_subtitle_margin_v(height=1280, subtitle_y_ratio=0.75), 320)

    def test_write_ass_file_uses_safe_margins_and_ratio_position(self):
        from app.utils.ffmpeg_helpers import write_ass_file

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "subtitle.ass"
            write_ass_file(
                subtitles=[SubtitleSpec(text="그런데 도시를 내려다봤죠", start_time=0.0, end_time=1.5)],
                visual_tone="neutral",
                output_path=output_path,
                width=1080,
                height=1920,
                subtitle_y_ratio=0.75,
                margin_l=100,
                margin_r=100,
                safe_width_ratio=0.84,
            )

            ass_text = output_path.read_text(encoding="utf-8")

        self.assertIn("PlayResX: 1080", ass_text)
        self.assertIn("PlayResY: 1920", ass_text)
        self.assertIn(",100,100,480,1", ass_text)
        self.assertIn("{\\q2\\fs114}", ass_text)
        self.assertIn("그런데 도시를", self._dialogue_visible_text(ass_text))
        self.assertIn("내려다봤죠", self._dialogue_visible_text(ass_text))
        self.assertNotIn("\\N", ass_text)

    def test_write_ass_file_uses_enlarged_single_line_font(self):
        from app.utils.ffmpeg_helpers import write_ass_file

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "subtitle.ass"
            write_ass_file(
                subtitles=[SubtitleSpec(text="내려다봤죠", start_time=0.0, end_time=1.5)],
                visual_tone="neutral",
                output_path=output_path,
            )

            ass_text = output_path.read_text(encoding="utf-8")

        self.assertIn("{\\q2\\fs114}", ass_text)
        self.assertIn("내려다봤죠", self._dialogue_visible_text(ass_text))

    def test_write_ass_file_smoke_generates_representative_sentences(self):
        from app.utils.ffmpeg_helpers import write_ass_file

        representative_sentences = [
            "그런데 도시를 내려다봤죠",
            "황금과 보석을",
            "모두 나누어주기로",
            "결심했어요",
            "하지만 제비는 끝까지 곁에 남았습니다",
            "왕자는 보석을 가난한 사람들에게 나누어주었어요",
            "진정한 행복은 나누는 데 있었습니다",
        ]
        subtitles = [
            SubtitleSpec(text=sentence, start_time=float(idx), end_time=float(idx + 1))
            for idx, sentence in enumerate(representative_sentences)
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "representative.ass"
            write_ass_file(subtitles=subtitles, visual_tone="neutral", output_path=output_path)
            ass_text = output_path.read_text(encoding="utf-8")

        self.assertIn("[V4+ Styles]", ass_text)
        self.assertIn("[Events]", ass_text)
        self.assertEqual(ass_text.count("Dialogue:"), len(representative_sentences))
        self.assertNotIn("\\N", ass_text)
        self.assertIn("{\\q2\\fs114}", ass_text)
        self.assertIn("그런데 도시를", self._dialogue_visible_text(ass_text))
        self.assertIn("내려다봤죠", self._dialogue_visible_text(ass_text))
        self.assertIn("{\\q2\\fs114}", ass_text)
        visible = self._dialogue_visible_text(ass_text)
        self.assertIn("그런데 도시를 내려다봤죠", visible)
        self.assertIn("황금과 보석을", visible)

    def test_build_subtitle_preview_reports_single_line_and_no_overflow(self):
        from app.services.subtitle_preview import build_subtitle_preview

        preview = build_subtitle_preview("그런데 도시를 내려다봤죠")

        self.assertEqual(preview["input"], "그런데 도시를 내려다봤죠")
        self.assertEqual(preview["wrapped"], "그런데 도시를 내려다봤죠")
        self.assertEqual(preview["lines"], ["그런데 도시를 내려다봤죠"])
        self.assertEqual(preview["line_count"], 1)
        self.assertEqual(preview["font_size"], 114)
        self.assertEqual(preview["subtitle_y_ratio"], 0.75)
        self.assertEqual(preview["target_y"], 1440)
        self.assertEqual(preview["margin_v"], 480)
        self.assertEqual(preview["safe_width_px"], 880)
        self.assertTrue(preview["overflow"])
        self.assertEqual(preview["warning"], "UPSTREAM_SPLIT_RECOMMENDED")
        self.assertNotIn("\\N", preview["wrapped"])

    def test_build_subtitle_preview_flags_long_single_card_for_upstream_split(self):
        from app.services.subtitle_preview import build_subtitle_preview

        preview = build_subtitle_preview(
            "황금과 보석을 모두 나누어주기로 결심했어요",
            font_size=92,
        )

        self.assertEqual(preview["line_count"], 1)
        self.assertTrue(preview["overflow"])
        self.assertEqual(preview["warning"], "UPSTREAM_SPLIT_RECOMMENDED")
        self.assertNotIn("\\N", preview["wrapped"])

    def test_build_subtitle_preview_detects_extreme_overflow(self):
        from app.services.subtitle_preview import build_subtitle_preview

        preview = build_subtitle_preview("아주아주아주아주아주아주아주아주아주긴단어")

        self.assertEqual(preview["line_count"], 1)
        self.assertTrue(preview["overflow"])
        self.assertEqual(preview["warning"], "UPSTREAM_SPLIT_RECOMMENDED")
        self.assertGreater(preview["estimated_width_px"], preview["safe_width_px"])
        self.assertNotIn("\\N", preview["wrapped"])

    def test_build_subtitle_preview_returns_p2_contract_fields(self):
        from app.services.subtitle_preview import build_subtitle_preview

        preview = build_subtitle_preview("그런데 도시를 내려다봤죠")

        expected_keys = {
            "input",
            "wrapped",
            "lines",
            "line_count",
            "font_size",
            "estimated_width_px",
            "estimated_line_widths",
            "safe_width_px",
            "usage_percent",
            "overflow",
            "warning",
            "subtitle_y_ratio",
            "margin_v",
            "ass_text",
            "shorts_safe_area",
        }
        self.assertTrue(expected_keys.issubset(preview.keys()))
        self.assertEqual(preview["estimated_width_px"], max(preview["estimated_line_widths"]))
        self.assertEqual(preview["safe_width_px"], 880)
        self.assertEqual(preview["line_count"], 1)
        self.assertEqual(preview["lines"], [preview["wrapped"]])
        self.assertEqual(preview["font_size"], 114)
        self.assertIn("{\\q2\\fs114}", preview["ass_text"])
        self.assertIn("그런데 도시를 내려다봤죠", self._dialogue_visible_text(preview["ass_text"]))
        self.assertNotIn("\\N", preview["ass_text"])

    def test_build_subtitle_preview_uses_single_line_font_policy(self):
        from app.services.subtitle_preview import build_subtitle_preview

        single = build_subtitle_preview("내려다봤죠")
        long_card = build_subtitle_preview("그런데 도시를 내려다봤죠")

        self.assertEqual(single["line_count"], 1)
        self.assertEqual(single["font_size"], 114)
        self.assertIn("{\\q2\\fs114}", single["ass_text"])
        self.assertEqual(self._dialogue_visible_text(single["ass_text"]), "내려다봤죠")
        self.assertEqual(long_card["line_count"], 1)
        self.assertEqual(long_card["font_size"], 114)
        self.assertIn("{\\q2\\fs114}", long_card["ass_text"])
        self.assertEqual(self._dialogue_visible_text(long_card["ass_text"]), "그런데 도시를 내려다봤죠")
        self.assertNotIn("\\N", long_card["ass_text"])

    def test_build_subtitle_preview_reports_youtube_shorts_safe_area(self):
        from app.services.subtitle_preview import build_subtitle_preview

        preview = build_subtitle_preview("그런데 도시를 내려다봤죠")
        safe_area = preview["shorts_safe_area"]

        self.assertEqual(safe_area["right_reserved_px"], 180)
        self.assertEqual(safe_area["bottom_reserved_px"], 320)
        self.assertEqual(safe_area["effective_safe_width_px"], 700)
        self.assertTrue(safe_area["target_y_safe"])

    def test_preview_matches_write_ass_file_dialogue_contract(self):
        from app.services.subtitle_preview import build_subtitle_preview
        from app.utils.ffmpeg_helpers import SubtitleSpec, write_ass_file

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "subtitle.ass"
            write_ass_file(
                subtitles=[SubtitleSpec(text="그런데 도시를 내려다봤죠", start_time=0.0, end_time=1.5)],
                visual_tone="neutral",
                output_path=output_path,
                width=1080,
                height=1920,
                subtitle_y_ratio=0.75,
                margin_l=100,
                margin_r=100,
                safe_width_ratio=0.84,
            )
            ass_text = output_path.read_text(encoding="utf-8")

        preview = build_subtitle_preview("그런데 도시를 내려다봤죠")

        self.assertIn(f",100,100,{preview['margin_v']},1", ass_text)
        self.assertIn("{\\q2\\fs114}", ass_text)
        self.assertEqual(self._dialogue_visible_text(preview["ass_text"]), "그런데 도시를 내려다봤죠")
        self.assertIn("그런데 도시를", self._dialogue_visible_text(ass_text))
        self.assertIn("내려다봤죠", self._dialogue_visible_text(ass_text))
        self.assertEqual(preview["wrapped"], "그런데 도시를 내려다봤죠")
        self.assertEqual(preview["line_count"], 1)
        self.assertNotIn("\\N", preview["ass_text"])
        self.assertNotIn("\\N", ass_text)


if __name__ == "__main__":
    unittest.main()
