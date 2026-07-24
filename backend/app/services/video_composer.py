"""
Video Composer — Orchestrates FFmpeg to assemble scene images,
audio, and subtitles into the final short-form video.

Pipeline:
  1. Ensure FFmpeg is installed (auto-install on Windows)
  2. Build individual scene clips (image + Ken Burns + subtitle + audio)
  3. Concatenate all clips into the final MP4
  4. Verify output integrity
"""
from __future__ import annotations
import asyncio
import logging
from pathlib import Path
from app.config import settings
from app.utils.ffmpeg_helpers import (
    SceneSpec,
    build_scene_video_cmd,
    build_concat_cmd,
    get_ffmpeg_path,
    assert_subtitles_valid_for_render,
)
from app.utils.ffmpeg_installer import ensure_ffmpeg

logger = logging.getLogger(__name__)


async def _run_ffmpeg(cmd: list[str], label: str = "") -> None:
    """Run an FFmpeg command with detailed error logging, executing on a thread to avoid asyncio loop issues."""
    import subprocess
    cmd_preview = " ".join(cmd[:8])
    logger.info(f"Running FFmpeg [{label}]: {cmd_preview}...")

    def _sync_run():
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    res = await asyncio.to_thread(_sync_run)
    stderr_text = res.stderr.decode("utf-8", errors="replace")

    if res.returncode != 0:
        logger.error(f"FFmpeg FAILED [{label}] (exit code {res.returncode})")
        logger.error(f"FFmpeg stderr: {stderr_text[-1000:]}")
        raise RuntimeError(
            f"FFmpeg failed [{label}] (exit {res.returncode}): "
            f"{stderr_text[-500:]}"
        )

    if "warning" in stderr_text.lower():
        logger.warning(f"FFmpeg warnings [{label}]: {stderr_text[-300:]}")

    logger.info(f"FFmpeg [{label}] completed successfully")


def _validate_scene_inputs(
    scenes: list,
    image_paths: list[Path],
    audio_data: list[dict],
    max_len: int = 9,
    safe_width_px: int | None = None,
    font_size: int = 114,
) -> None:
    """Validate all inputs before starting the render."""
    if len(scenes) != len(image_paths):
        raise ValueError(
            f"Scene count ({len(scenes)}) != image count ({len(image_paths)})"
        )
    if len(scenes) != len(audio_data):
        raise ValueError(
            f"Scene count ({len(scenes)}) != audio count ({len(audio_data)})"
        )

    for i, img in enumerate(image_paths):
        if not img.exists():
            raise FileNotFoundError(f"Image not found: {img}")
        if img.stat().st_size == 0:
            raise ValueError(f"Image file is empty: {img}")

    for i, audio in enumerate(audio_data):
        path = audio["path"]
        if not Path(path).exists():
            raise FileNotFoundError(f"Audio not found: {path}")
        subtitles = audio.get("subtitles") or []
        if subtitles:
            scene_number = getattr(scenes[i], "scene_number", i + 1)
            assert_subtitles_valid_for_render(
                subtitles, max_len=max_len, safe_width_px=safe_width_px, font_size=font_size
            )


async def compose_video(
    scenes: list,
    image_paths: list[Path],
    audio_data: list[dict],
    job_dir: Path,
    on_progress: callable = None,
    bgm_name: str | None = "moonlight",
    use_crossfade: bool = True,
    crossfade_duration: float = 0.4,
    video_width: int | None = None,
    video_height: int | None = None,
    subtitle_font_size: int | None = None,
    subtitle_max_len: int = 9,
    animated_clips: dict[int, Path] | None = None,
) -> Path:
    """
    Compose the final video from images, audio, and narration text.

    video_width/height/subtitle_font_size default to the shortform config values
    (portrait 1080x1920, font 114). A longform caller passes landscape dims, a
    smaller font, and a larger subtitle_max_len so cards aren't over-fragmented on
    a wide frame.
    """
    # Resolve render dimensions: explicit longform overrides win; else shortform config.
    render_w = video_width if video_width is not None else settings.video_width
    render_h = video_height if video_height is not None else settings.video_height
    render_font = subtitle_font_size if subtitle_font_size is not None else 114
    # Subtitle width validation must use the ACTUAL render width, not the default
    # 1080. Without this a wide-frame longform card is wrongly rejected as "too wide".
    from app.utils.ffmpeg_helpers import calculate_subtitle_safe_width
    render_safe_width = calculate_subtitle_safe_width(video_width=render_w)

    # ── Step 0: Ensure FFmpeg is installed ──
    logger.info("Checking FFmpeg availability...")
    try:
        ffmpeg_path = ensure_ffmpeg()
        logger.info(f"FFmpeg ready at: {ffmpeg_path}")
    except Exception as e:
        logger.error(f"FFmpeg setup failed: {e}")
        raise RuntimeError(f"FFmpeg is required but not available: {e}")

    # ── Validate inputs ──
    _validate_scene_inputs(
        scenes, image_paths, audio_data,
        max_len=subtitle_max_len, safe_width_px=render_safe_width, font_size=render_font,
    )

    scenes_dir = job_dir / "scene_videos"
    scenes_dir.mkdir(parents=True, exist_ok=True)

    # ── Build scene specs ──
    animated_clips = animated_clips or {}
    scene_specs: list[SceneSpec] = []
    prev_image_path = None
    for scene, img_path, audio in zip(scenes, image_paths, audio_data):
        img_abs = img_path.resolve() if img_path else None
        is_first = (img_abs != prev_image_path)
        prev_image_path = img_abs

        # Manual mode: this scene may have a pre-generated image-to-video clip.
        clip_path = animated_clips.get(scene.scene_number)

        spec = SceneSpec(
            image_path=img_path,
            audio_path=Path(audio["path"]),
            narration_text=scene.narration or "",
            duration=audio["duration"],
            scene_number=scene.scene_number,
            is_first_appearance=is_first,
            subtitles=audio.get("subtitles"),
            visual_tone=getattr(scene, "visual_tone", "neutral"),
            video_clip_path=Path(clip_path) if clip_path else None,
        )
        scene_specs.append(spec)

    total_steps = len(scene_specs) + 1  # +1 for final concat

    # ── Step 1: Generate individual scene videos ──
    logger.info(f"Rendering {len(scene_specs)} scene clips...")
    scene_video_paths: list[Path] = []

    for i, spec in enumerate(scene_specs):
        output_path = scenes_dir / f"scene_{spec.scene_number:02d}.mp4"

        cmd = build_scene_video_cmd(
            spec=spec,
            output_path=output_path,
            width=render_w,
            height=render_h,
            fps=settings.video_fps,
            subtitle_font_size=render_font,
        )

        try:
            await _run_ffmpeg(cmd, label=f"scene_{spec.scene_number:02d}")

            if not output_path.exists() or output_path.stat().st_size == 0:
                raise RuntimeError(f"Scene video was not created: {output_path}")

            scene_video_paths.append(output_path)

        except Exception as e:
            logger.error(f"Failed to render scene {spec.scene_number}: {e}")
            logger.info(f"Retrying scene {spec.scene_number} without subtitle...")
            try:
                fallback_cmd = _build_fallback_cmd(spec, output_path, width=render_w, height=render_h)
                await _run_ffmpeg(fallback_cmd, label=f"scene_{spec.scene_number:02d}_fallback")
                scene_video_paths.append(output_path)
            except Exception as e2:
                raise RuntimeError(
                    f"Scene {spec.scene_number} render failed even with fallback: {e2}"
                ) from e

        if on_progress:
            await on_progress(i + 1, total_steps)

    # ── Step 2: Concatenate all scene videos ──
    logger.info(f"Concatenating {len(scene_video_paths)} scene clips...")
    final_output = job_dir / "final.mp4"

    if use_crossfade:
        from app.utils.ffmpeg_helpers import build_crossfade_concat_cmd
        logger.info(f"Using crossfade concatenation (duration: {crossfade_duration}s)...")
        concat_cmd = build_crossfade_concat_cmd(
            scene_videos=scene_video_paths,
            output_path=final_output,
            crossfade_duration=crossfade_duration,
        )
    else:
        concat_list = job_dir / "concat_list.txt"
        concat_cmd = build_concat_cmd(
            scene_videos=scene_video_paths,
            concat_list_path=concat_list,
            output_path=final_output,
        )
    await _run_ffmpeg(concat_cmd, label="concat_final")

    if not final_output.exists():
        raise RuntimeError("Final video file was not created")

    # ── Step 3: Mix BGM if requested ──
    if bgm_name and bgm_name.lower() != "none":
        bgm_file = None
        bgm_dirs = [
            Path("backend/app/assets/bgm"),
            Path("app/assets/bgm"),
            Path(__file__).parent.parent / "assets" / "bgm"
        ]
        
        # 1. Try exact match first
        for d in bgm_dirs:
            if d.exists():
                candidate = d / f"{bgm_name}.mp3"
                if candidate.exists():
                    bgm_file = candidate
                    break
                    
        # 2. Try normalized case/space-insensitive matching
        if not bgm_file:
            def normalize_name(s: str) -> str:
                return "".join(c for c in s.lower() if c.isalnum())
            target_norm = normalize_name(bgm_name)
            
            for d in bgm_dirs:
                if d.exists() and not bgm_file:
                    for candidato in d.glob("*.mp3"):
                        if normalize_name(candidato.stem) == target_norm:
                            bgm_file = candidato
                            logger.info(f"Resolved BGM '{bgm_name}' to '{candidato.name}' via normalization.")
                            break
        if bgm_file and bgm_file.exists():
            logger.info(f"BGM file found: {bgm_file}. Mixing into final video...")
            mixed_output = job_dir / "final_with_bgm.mp4"
            from app.utils.ffmpeg_helpers import mix_bgm_to_video
            try:
                await mix_bgm_to_video(
                    video_path=final_output,
                    bgm_path=bgm_file,
                    output_path=mixed_output,
                    bgm_volume=settings.bgm_volume,
                    hook_duration=scene_specs[0].duration if scene_specs else None,
                )
                if mixed_output.exists() and mixed_output.stat().st_size > 0:
                    # Replace final_output with the mixed version
                    final_output = mixed_output
                    logger.info("Successfully mixed BGM into final video")
            except Exception as mix_err:
                logger.error(f"Failed to mix BGM: {mix_err}. Proceeding with clean narration video.")
        else:
            logger.warning(f"BGM file {bgm_name}.mp3 not found in BGM directories. Skipping BGM mixing.")

    final_size_mb = final_output.stat().st_size / (1024 * 1024)
    if final_size_mb < 0.01:
        raise RuntimeError(f"Final video is suspiciously small ({final_size_mb:.3f} MB)")

    total_duration = sum(spec.duration for spec in scene_specs)

    if on_progress:
        await on_progress(total_steps, total_steps)

    logger.info(
        f"✅ Final video rendered → {final_output} "
        f"({final_size_mb:.1f} MB, ~{total_duration:.1f}s, "
        f"{len(scene_specs)} scenes)"
    )
    return final_output


def _build_fallback_cmd(
    spec: SceneSpec,
    output_path: Path,
    width: int | None = None,
    height: int | None = None,
) -> list[str]:
    """
    Build a simplified FFmpeg command without subtitle overlay.
    """
    ffmpeg = get_ffmpeg_path()
    fps = settings.video_fps
    total_frames = int(spec.duration * fps)
    w = width if width is not None else settings.video_width
    h = height if height is not None else settings.video_height

    zoompan = (
        f"zoompan=z='min(zoom+0.0005,1.15)'"
        f":d={total_frames}"
        f":x='iw/2-(iw/zoom/2)'"
        f":y='ih/2-(ih/zoom/2)'"
        f":s={w}x{h}"
        f":fps={fps}"
    )

    # Prescale to 3× the target frame (correct for both portrait and landscape).
    filter_complex = f"[0:v]scale={w * 3}:{h * 3},{zoompan}[outv]"

    return [
        ffmpeg, "-y",
        "-loop", "1",
        "-i", str(spec.image_path),
        "-i", str(spec.audio_path),
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-map", "1:a",
        "-c:v", "libx264",
        # Match the main path's near-visually-lossless quality (build_scene_video_cmd
        # uses medium/crf 18). This fallback drops only the subtitle burn, not fidelity.
        "-preset", "medium",
        "-crf", "18",
        "-c:a", "aac",
        "-b:a", "128k",
        "-t", str(spec.duration),
        "-pix_fmt", "yuv420p",
        "-shortest",
        str(output_path),
    ]
