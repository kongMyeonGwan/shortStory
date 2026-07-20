import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.services.subtitle_preview import build_subtitle_preview
from app.utils.ffmpeg_helpers import SubtitleSpec, get_ffmpeg_path, write_ass_file


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "masterpiece_subtitles.json"


class TestSubtitleRenderSmoke(unittest.TestCase):
    def _visible_text(self, text: str) -> str:
        return re.sub(r"\{[^}]+\}", "", text)

    def _style_fields(self, ass_text: str) -> dict[str, str]:
        format_line = next(line for line in ass_text.splitlines() if line.startswith("Format: Name,"))
        style_line = next(line for line in ass_text.splitlines() if line.startswith("Style: Default"))
        keys = [part.strip() for part in format_line.removeprefix("Format:").split(",")]
        values = [part.strip() for part in style_line.removeprefix("Style:").split(",")]
        return dict(zip(keys, values))

    def _load_samples(self):
        data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        return data["samples"]

    def test_masterpiece_fixture_preview_regression_contract(self):
        for sample in self._load_samples():
            preview = build_subtitle_preview(sample)

            self.assertEqual(preview["line_count"], 1, sample)
            self.assertEqual(preview["wrapped"].count("\\N"), 0, sample)
            self.assertNotIn("\\N", preview["ass_text"], sample)
            self.assertEqual(preview["font_size"], 114, sample)
            self.assertIn("safe_width_px", preview)
            self.assertIn("usage_percent", preview)
            self.assertIn("shorts_safe_area", preview)
            self.assertTrue(preview["shorts_safe_area"]["target_y_safe"], sample)

    def test_1080x1920_ass_generation_matches_preview_contract_for_fixture(self):
        samples = self._load_samples()
        subtitles = [
            SubtitleSpec(text=sample, start_time=float(idx), end_time=float(idx + 1))
            for idx, sample in enumerate(samples)
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "fixture.ass"
            write_ass_file(
                subtitles=subtitles,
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

        self.assertIn("PlayResX: 1080", ass_text)
        self.assertIn("PlayResY: 1920", ass_text)
        self.assertIn(",100,100,480,1", ass_text)
        self.assertEqual(ass_text.count("Dialogue:"), len(samples))

        for sample in samples:
            preview = build_subtitle_preview(sample)
            self.assertIn("{\\q2\\fs114}", ass_text, sample)
            self.assertIn(self._visible_text(preview["ass_text"]), self._visible_text(ass_text), sample)
            self.assertEqual(preview["line_count"], 1, sample)
            self.assertNotIn("\\N", preview["ass_text"], sample)

    def test_1080x1920_mp4_render_smoke_with_fixture_subtitles(self):
        try:
            ffmpeg = get_ffmpeg_path()
        except Exception as exc:
            self.skipTest(f"FFmpeg unavailable: {exc}")

        samples = self._load_samples()
        subtitles = [
            SubtitleSpec(text=sample, start_time=float(idx), end_time=float(idx + 1))
            for idx, sample in enumerate(samples)
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ass_path = tmp / "fixture.ass"
            image_path = tmp / "blank.png"
            audio_path = tmp / "silent.wav"
            output_path = tmp / "subtitle_smoke.mp4"

            write_ass_file(
                subtitles=subtitles,
                visual_tone="neutral",
                output_path=ass_path,
                width=1080,
                height=1920,
                subtitle_y_ratio=0.75,
            )

            make_image = subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=4", "-frames:v", "1", str(image_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            if make_image.returncode != 0:
                self.skipTest("FFmpeg image generation unavailable")

            make_audio = subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-t", "4", str(audio_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            if make_audio.returncode != 0:
                self.skipTest("FFmpeg audio generation unavailable")

            ass_filter_path = str(ass_path.resolve()).replace("\\", "/")
            if ":" in ass_filter_path:
                drive, rest = ass_filter_path.split(":", 1)
                ass_filter_path = f"{drive}\\:{rest}"

            render = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-loop", "1",
                    "-i", str(image_path),
                    "-i", str(audio_path),
                    "-vf", f"subtitles='{ass_filter_path}'",
                    "-map", "0:v",
                    "-map", "1:a",
                    "-t", "4",
                    "-pix_fmt", "yuv420p",
                    str(output_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            self.assertEqual(render.returncode, 0, render.stderr.decode("utf-8", errors="replace")[-500:])
            self.assertTrue(output_path.exists())
            self.assertGreater(output_path.stat().st_size, 0)

    def test_subtitle_preview_png_generation_is_feasible(self):
        try:
            ffmpeg = get_ffmpeg_path()
        except Exception as exc:
            self.skipTest(f"FFmpeg unavailable: {exc}")

        preview = build_subtitle_preview("그런데 도시를 내려다봤죠")
        self.assertEqual(preview["line_count"], 1)
        self.assertNotIn("\\N", preview["ass_text"])

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ass_path = tmp / "preview.ass"
            png_path = tmp / "subtitle_preview.png"
            write_ass_file(
                subtitles=[SubtitleSpec(text=preview["input"], start_time=0.0, end_time=1.0)],
                visual_tone="neutral",
                output_path=ass_path,
                width=1080,
                height=1920,
                subtitle_y_ratio=0.75,
            )

            ass_filter_path = str(ass_path.resolve()).replace("\\", "/")
            if ":" in ass_filter_path:
                drive, rest = ass_filter_path.split(":", 1)
                ass_filter_path = f"{drive}\\:{rest}"

            render = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f", "lavfi",
                    "-i", "color=c=black:s=1080x1920:d=1",
                    "-vf", f"subtitles='{ass_filter_path}'",
                    "-frames:v", "1",
                    str(png_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            self.assertEqual(render.returncode, 0, render.stderr.decode("utf-8", errors="replace")[-500:])
            self.assertTrue(png_path.exists())
            self.assertGreater(png_path.stat().st_size, 0)

    def test_single_line_cards_render_smoke_without_multiline_ass_dialogue(self):
        try:
            ffmpeg = get_ffmpeg_path()
        except Exception as exc:
            self.skipTest(f"FFmpeg unavailable: {exc}")

        subtitles = [
            SubtitleSpec(text="페어 도시로", start_time=0.0, end_time=1.0),
            SubtitleSpec(text="날아갔습니다", start_time=1.0, end_time=2.0),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ass_path = tmp / "single_line_cards.ass"
            png_path = tmp / "single_line_cards.png"

            write_ass_file(
                subtitles=subtitles,
                visual_tone="neutral",
                output_path=ass_path,
                width=1080,
                height=1920,
                subtitle_y_ratio=0.75,
            )

            ass_text = ass_path.read_text(encoding="utf-8")
            dialogue_lines = [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]
            self.assertEqual(len(dialogue_lines), 2)
            for dialogue in dialogue_lines:
                self.assertNotIn("\\N", dialogue)

            ass_filter_path = str(ass_path.resolve()).replace("\\", "/")
            if ":" in ass_filter_path:
                drive, rest = ass_filter_path.split(":", 1)
                ass_filter_path = f"{drive}\\:{rest}"

            render = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f", "lavfi",
                    "-i", "color=c=black:s=1080x1920:d=2",
                    "-vf", f"subtitles='{ass_filter_path}'",
                    "-frames:v", "1",
                    str(png_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            self.assertEqual(render.returncode, 0, render.stderr.decode("utf-8", errors="replace")[-500:])
            self.assertTrue(png_path.exists())
            self.assertGreater(png_path.stat().st_size, 0)
    def test_rendered_korean_capture_uses_stable_ass_style_and_text(self):
        try:
            ffmpeg = get_ffmpeg_path()
        except Exception as exc:
            self.skipTest(f"FFmpeg unavailable: {exc}")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ass_path = tmp / "korean.ass"
            png_path = tmp / "korean.png"
            write_ass_file(
                subtitles=[SubtitleSpec(text="한글 정상 출력", start_time=0.0, end_time=1.0)],
                visual_tone="neutral",
                output_path=ass_path,
                width=1080,
                height=1920,
                subtitle_y_ratio=0.75,
            )

            raw = ass_path.read_bytes()
            ass_text = raw.decode("utf-8-sig")
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            self.assertIn("Style: Default,Malgun Gothic", ass_text)
            self.assertIn("{\\q2\\fs114}", ass_text)
            self.assertIn("한글 정상", self._visible_text(ass_text))
            self.assertIn("출력", self._visible_text(ass_text))
            fields = self._style_fields(ass_text)
            self.assertEqual(fields["BorderStyle"], "1")          # outline only
            self.assertEqual(fields["PrimaryColour"], "&H00FFFFFF")
            # The translucent box is drawn by ffmpeg drawbox, not the ASS — no
            # leftover inline box-alpha tag here.
            self.assertNotIn("\\4a", ass_text)
            self.assertNotIn("\\N", ass_text)

            ass_filter_path = str(ass_path.resolve()).replace("\\", "/")
            if ":" in ass_filter_path:
                drive, rest = ass_filter_path.split(":", 1)
                ass_filter_path = f"{drive}\\:{rest}"

            render = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f", "lavfi",
                    "-i", "color=c=black:s=1080x1920:d=1",
                    "-vf", f"subtitles='{ass_filter_path}'",
                    "-frames:v", "1",
                    str(png_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            self.assertEqual(render.returncode, 0, render.stderr.decode("utf-8", errors="replace")[-500:])
            self.assertTrue(png_path.exists())
            self.assertGreater(png_path.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
