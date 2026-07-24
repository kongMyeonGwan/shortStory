"""
Longform Pipeline — a SEPARATE, lean pipeline for long (10min–2hr) horizontal
narration videos. It deliberately does NOT reuse run_pipeline (shortform): the
shortform path is left completely untouched.

Key differences from shortform:
  • Horizontal 16:9 (1920x1080) instead of vertical 9:16.
  • IMAGE REUSE — a small pool of landscape images spread across many scenes
    (generate_longform_scene_images), instead of one image per scene.
  • The two per-scene GPT-4o VISION QA passes are SKIPPED (they'd cost ~1000
    calls on a 2-hr job and are meaningless when images are reused).
  • Longer subtitle cards + smaller font suited to a wide frame.
  • Demuxer concat (not the all-clips crossfade filtergraph) to stay memory-safe
    at hundreds of clips.

It reuses the shared, format-agnostic building blocks: script generation, story
blueprint, TTS-with-timestamps, subtitle alignment helpers, and compose_video
(which is now parameterized for dimensions/font/card length).
"""
from __future__ import annotations
import json
import logging
import uuid
from pathlib import Path
from typing import AsyncGenerator, Optional

from app.config import settings
from app.models import GenerateRequest, JobStep, SSEEvent
from app.services.script_generator import generate_script, load_spec_document
from app.services.duration_scaling_engine import build_story_blueprint
from app.services.story_planner_engine import build_story_plan
from app.services.image_generator import generate_longform_scene_images
from app.services.tts_generator import generate_all_audio_with_timestamps, get_audio_duration
from app.services.video_composer import compose_video

# Reuse the shortform subtitle helpers (they are format-agnostic).
from app.services.pipeline import (
    jobs,
    _split_text_into_phrases,
    _align_subtitles,
    _is_cjk,
    generate_metadata_from_script,
)
from app.utils.ffmpeg_helpers import (
    SubtitleSpec,
    trim_trailing_silence_from_audio,
    change_audio_speed,
    pad_audio_with_silence,
)

logger = logging.getLogger(__name__)


async def run_longform_pipeline(
    request: GenerateRequest,
    voice_id: Optional[str] = None,
    job_id: Optional[str] = None,
) -> AsyncGenerator[SSEEvent, None]:
    """Generate a longform horizontal narration video, streaming SSE progress."""
    job_id = job_id or uuid.uuid4().hex[:8]
    job_dir = Path(settings.output_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    jobs[job_id] = {"status": "running", "job_id": job_id, "mode": "longform"}

    # Longform render settings (horizontal). Shortform config values are untouched.
    lf_w = settings.longform_video_width
    lf_h = settings.longform_video_height
    lf_font = settings.longform_subtitle_font_size
    lf_max_len = settings.longform_subtitle_max_cjk_chars
    lf_img_size = settings.longform_image_size
    lf_max_images = settings.longform_images_per_story

    try:
        # ── Step 1: Script generation ────────────────────────────────
        yield SSEEvent(step=JobStep.SCRIPT, progress=5.0,
                       message="📝 롱폼 대본을 생성하고 있습니다...")

        style_prefix = ""
        story_plan = build_story_plan(
            duration_seconds=request.duration_seconds,
            topic=request.topic,
            manual_story=request.story,
        )
        story_blueprint = build_story_blueprint(
            duration_seconds=request.duration_seconds,
            topic=request.topic,
            essence=request.story,
            story_plan=story_plan,
            story_structure=None,
            voice_speed_factor=request.voice_speed_factor,
        )
        script = await generate_script(
            topic=request.topic,
            language=request.language,
            duration_seconds=request.duration_seconds,
            essence=None,
            style_prefix=style_prefix,
            voice_speed_factor=request.voice_speed_factor,
            manual_story=request.story,
            manual_verbatim=getattr(request, "manual_verbatim", False),
            story_blueprint=story_blueprint,
            spec_document=load_spec_document("LONGFORM.md"),
        )
        (job_dir / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")
        jobs[job_id]["num_scenes"] = len(script.scenes)

        yield SSEEvent(step=JobStep.SCRIPT, progress=20.0,
                       message=f"✅ 대본 완성 ({len(script.scenes)}개 장면)",
                       data={"title": script.title,
                             "character_sheet": script.character_sheet,
                             "scenes": [s.model_dump() for s in script.scenes]})

        # ── Step 2: Images (REUSE a small pool across many scenes) ────
        yield SSEEvent(step=JobStep.IMAGES, progress=25.0,
                       message="🎨 장면 이미지를 생성합니다 (재사용 방식)...")

        async def _img_progress(done: int, total: int):
            pass  # coarse progress is enough; detailed % streamed below

        image_paths = await generate_longform_scene_images(
            scenes=script.scenes,
            job_dir=job_dir,
            character_sheet=script.character_sheet,
            visual_style=request.visual_style,
            max_images=lf_max_images,
            image_size=lf_img_size,
            on_progress=_img_progress,
        )
        # Expose images by scene for the frontend script view.
        yield SSEEvent(step=JobStep.IMAGES, progress=45.0,
                       message=f"✅ 이미지 생성 완료 (재사용 {min(lf_max_images, len(script.scenes))}장)",
                       data={"images": [
                           {"scene_number": s.scene_number,
                            "url": f"/outputs/{job_id}/images/{Path(p).name}"}
                           for s, p in zip(script.scenes, image_paths)
                       ]})

        # ── Step 3: TTS + subtitles ──────────────────────────────────
        yield SSEEvent(step=JobStep.TTS, progress=50.0,
                       message=f"🎙️ {len(script.scenes)}개 장면 나레이션을 생성합니다...")

        audio_results = await generate_all_audio_with_timestamps(
            scenes=script.scenes,
            job_dir=job_dir,
            language=request.language,
            voice_id=voice_id,
        )

        audio_data = []
        for scene, audio in zip(script.scenes, audio_results):
            text = scene.narration or ""
            audio_path = Path(audio["path"])

            await trim_trailing_silence_from_audio(audio_path)
            original_duration = get_audio_duration(audio_path)

            speed_factor = request.voice_speed_factor
            if speed_factor != 1.0:
                await change_audio_speed(audio_path, speed_factor)
                original_duration = original_duration / speed_factor
                alignment = audio.get("alignment")
                if alignment:
                    for key in ("character_start_times_seconds", "character_end_times_seconds"):
                        if key in alignment:
                            alignment[key] = [t / speed_factor for t in alignment[key]]

            # Longform uses no crossfade; a small, uniform gap between scenes.
            pre_pause = 0.05
            post_pause = 0.20
            await pad_audio_with_silence(audio_path, pre_pause, post_pause)
            audio["duration"] = get_audio_duration(audio_path)

            max_len = lf_max_len if _is_cjk(text) else lf_max_len * 2
            phrases = _split_text_into_phrases(text, max_len=max_len)
            aligned = _align_subtitles(
                text=text, phrases=phrases,
                alignment=audio.get("alignment"), total_duration=original_duration,
            )
            subtitles = [
                SubtitleSpec(text=a["text"], start_time=a["start"] + pre_pause,
                             end_time=a["end"] + pre_pause)
                for a in aligned
            ]
            if subtitles:
                subtitles[-1].end_time = audio["duration"]

            audio_data.append({
                "path": str(audio_path),
                "duration": audio["duration"],
                "scene_number": audio["scene_number"],
                "subtitles": subtitles,
            })

        total_audio = sum(a["duration"] for a in audio_data)
        yield SSEEvent(step=JobStep.TTS, progress=70.0,
                       message=f"✅ 나레이션 완료 (총 {total_audio/60:.1f}분)")

        # ── Step 4: Render (horizontal, demuxer concat, no vision QA) ─
        yield SSEEvent(step=JobStep.RENDER, progress=75.0,
                       message="🎬 롱폼 영상을 렌더링합니다...")

        final_path = await compose_video(
            scenes=script.scenes,
            image_paths=[Path(p) for p in image_paths],
            audio_data=audio_data,
            job_dir=job_dir,
            bgm_name=request.bgm_name,
            use_crossfade=False,          # demuxer concat — memory-safe at scale
            video_width=lf_w,
            video_height=lf_h,
            subtitle_font_size=lf_font,
            subtitle_max_len=lf_max_len,
        )

        description, hashtags = generate_metadata_from_script(script)
        final_url = f"/outputs/{job_id}/{Path(final_path).name}"
        jobs[job_id].update({
            "status": "completed",
            "video_path": str(final_path),
            "final_mp4_path": str(final_path),
            "download_url": final_url,
            "title": script.title,
            "description": description,
            "hashtags": hashtags,
            "total_duration": total_audio,
        })

        yield SSEEvent(step=JobStep.COMPLETED, progress=100.0,
                       message=f"✅ 롱폼 영상 완성! (약 {total_audio/60:.1f}분)",
                       result_url=final_url)

    except Exception as e:
        logger.exception("Longform pipeline failed: %s", e)
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["error"] = str(e)
        yield SSEEvent(step=JobStep.FAILED, progress=0.0,
                       message="❌ 롱폼 생성 실패", error=str(e))
