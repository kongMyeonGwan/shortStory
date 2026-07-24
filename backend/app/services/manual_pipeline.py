"""
Manual (semi-auto) shortform pipeline — image-to-video on user-selected scenes.

Two phases with a user-interaction gate in between (the full-auto run_pipeline is
NOT touched):

  Phase 1  run_manual_images_phase: script + images, persist a manifest, then STOP
           and emit an `images` SSE event listing the scenes + suggested motion
           prompts. The frontend shows the images and lets the user pick which to
           animate.
  Phase 2  run_manual_render_phase: given the chosen scene numbers (+ optional
           motion prompt overrides), animate only those images via Seedance 2.0
           (video_animator), then TTS + subtitle align + compose_video with the
           animated clips mixed in.

Reuses the shared, format-agnostic building blocks (same ones the auto path uses):
generate_script, generate_scene_images, generate_all_audio_with_timestamps,
compose_video, and the pipeline subtitle helpers.
"""
from __future__ import annotations
import json
import logging
import uuid
from pathlib import Path
from typing import AsyncGenerator, Optional

from app.config import settings
from app.models import GenerateRequest, JobStep, SSEEvent, Script, ScriptScene
from app.services.script_generator import generate_script, load_spec_document
from app.services.duration_scaling_engine import build_story_blueprint
from app.services.story_planner_engine import build_story_plan
from app.services.image_generator import generate_scene_images
from app.services.tts_generator import generate_all_audio_with_timestamps, get_audio_duration
from app.services.video_composer import compose_video
from app.services.video_animator import animate_image_seedance, build_motion_prompt
from app.services.pipeline import (
    jobs,
    _split_text_into_phrases,
    _align_subtitles,
    _is_cjk,
    _get_subtitle_card_max_len,
    generate_metadata_from_script,
)
from app.utils.ffmpeg_helpers import (
    SubtitleSpec,
    trim_trailing_silence_from_audio,
    change_audio_speed,
    pad_audio_with_silence,
)

logger = logging.getLogger(__name__)

_MANIFEST_NAME = "manual_manifest.json"


def _manifest_path(job_dir: Path) -> Path:
    return job_dir / _MANIFEST_NAME


async def run_manual_images_phase(
    request: GenerateRequest,
    voice_id: Optional[str] = None,
    job_id: Optional[str] = None,
) -> AsyncGenerator[SSEEvent, None]:
    """Phase 1: generate script + images, persist a manifest, then pause."""
    job_id = job_id or uuid.uuid4().hex[:8]
    job_dir = Path(settings.output_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    jobs[job_id] = {"status": "awaiting_selection", "job_id": job_id, "mode": "manual"}

    try:
        yield SSEEvent(step=JobStep.SCRIPT, progress=5.0,
                       message="📝 대본을 생성하고 있습니다...")

        from app.services.style_registry import VISUAL_STYLES
        style_prefix = None
        if request.visual_style and request.visual_style.lower() in VISUAL_STYLES:
            style_prefix = VISUAL_STYLES[request.visual_style.lower()]["prefix"]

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
            spec_document=load_spec_document("SHORT.md"),
        )
        (job_dir / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")

        yield SSEEvent(step=JobStep.SCRIPT, progress=25.0,
                       message=f"✅ 대본 완성 ({len(script.scenes)}개 장면)")

        yield SSEEvent(step=JobStep.IMAGES, progress=30.0,
                       message=f"🎨 {len(script.scenes)}개 장면 이미지를 생성합니다...")

        image_paths = await generate_scene_images(
            scenes=script.scenes,
            job_dir=job_dir,
            character_sheet=script.character_sheet,
            visual_style=request.visual_style,
        )

        # Persist everything phase 2 needs to resume without recomputation.
        scenes_meta = []
        for scene, img in zip(script.scenes, image_paths):
            scenes_meta.append({
                "scene_number": scene.scene_number,
                "narration": scene.narration or "",
                "image_url": f"/outputs/{job_id}/images/{Path(img).name}",
                "image_path": str(img),
                "suggested_motion_prompt": build_motion_prompt(
                    narration=scene.narration or "", image_prompt=scene.image_prompt or ""
                ),
            })
        manifest = {
            "job_id": job_id,
            "request": request.model_dump(),
            "voice_id": voice_id,
            "scenes": scenes_meta,
        }
        _manifest_path(job_dir).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["status"] = "awaiting_selection"

        # Pause here: tell the frontend the images are ready for selection.
        yield SSEEvent(
            step=JobStep.IMAGES,
            progress=50.0,
            message="⏸️ 이미지가 준비되었습니다. 움직일 장면을 선택하세요.",
            data={
                "phase": "awaiting_selection",
                "job_id": job_id,
                "title": script.title,
                "scenes": scenes_meta,
            },
        )

    except Exception as e:
        logger.exception("Manual phase 1 (images) failed: %s", e)
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["error"] = str(e)
        yield SSEEvent(step=JobStep.FAILED, progress=0.0,
                       message="❌ 이미지 생성 실패", error=str(e))


async def run_manual_render_phase(
    job_id: str,
    selections: list[dict],
    voice_id: Optional[str] = None,
) -> AsyncGenerator[SSEEvent, None]:
    """Phase 2: animate the selected scenes, then TTS + render.

    selections: [{"scene_number": int, "motion_prompt": str|None}, ...]
    """
    job_dir = Path(settings.output_dir) / job_id
    manifest_path = _manifest_path(job_dir)
    if not manifest_path.exists():
        yield SSEEvent(step=JobStep.FAILED, progress=0.0,
                       message="❌ 세션을 찾을 수 없습니다", error=f"manifest missing for job {job_id}")
        return

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        request = GenerateRequest(**manifest["request"])
        voice_id = voice_id or manifest.get("voice_id")
        script = Script(**json.loads((job_dir / "script.json").read_text(encoding="utf-8")))
        scenes_meta = {s["scene_number"]: s for s in manifest["scenes"]}
        jobs[job_id] = {"status": "running", "job_id": job_id, "mode": "manual"}

        # Map selection → motion prompt (fall back to the suggested one).
        selected: dict[int, str] = {}
        for sel in selections or []:
            n = int(sel.get("scene_number"))
            prompt = (sel.get("motion_prompt") or "").strip() or scenes_meta.get(n, {}).get("suggested_motion_prompt", "")
            selected[n] = prompt

        # ── Animate selected scenes (image-to-video) ──
        anim_dir = job_dir / "animated"
        anim_dir.mkdir(parents=True, exist_ok=True)
        animated_clips: dict[int, Path] = {}
        if selected:
            yield SSEEvent(step=JobStep.IMAGES, progress=55.0,
                           message=f"🎞️ 선택한 {len(selected)}개 장면을 영상으로 만드는 중...")
            for n, prompt in selected.items():
                meta = scenes_meta.get(n)
                if not meta:
                    continue
                out = anim_dir / f"scene_{n:02d}_anim.mp4"
                clip = await animate_image_seedance(
                    image_path=Path(meta["image_path"]),
                    output_path=out,
                    motion_prompt=prompt,
                    duration=settings.i2v_clip_seconds,
                    width=settings.video_width,
                    height=settings.video_height,
                )
                animated_clips[n] = clip

        # ── TTS + subtitles (shortform cadence, same helpers as auto path) ──
        yield SSEEvent(step=JobStep.TTS, progress=65.0,
                       message=f"🎙️ {len(script.scenes)}개 장면 나레이션을 생성합니다...")

        audio_results = await generate_all_audio_with_timestamps(
            scenes=script.scenes, job_dir=job_dir, language=request.language, voice_id=voice_id,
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

            pre_pause, post_pause = 0.05, 0.20
            await pad_audio_with_silence(audio_path, pre_pause, post_pause)
            audio["duration"] = get_audio_duration(audio_path)

            max_len = _get_subtitle_card_max_len(scene_number=scene.scene_number, is_cjk=_is_cjk(text))
            phrases = _split_text_into_phrases(text, max_len=max_len)
            aligned = _align_subtitles(text=text, phrases=phrases,
                                       alignment=audio.get("alignment"), total_duration=original_duration)
            subtitles = [SubtitleSpec(text=a["text"], start_time=a["start"] + pre_pause,
                                      end_time=a["end"] + pre_pause) for a in aligned]
            if subtitles:
                subtitles[-1].end_time = audio["duration"]

            audio_data.append({"path": str(audio_path), "duration": audio["duration"],
                               "scene_number": audio["scene_number"], "subtitles": subtitles})

        # ── Render (shortform vertical, animated clips mixed in) ──
        yield SSEEvent(step=JobStep.RENDER, progress=80.0,
                       message="🎬 최종 영상을 렌더링합니다...")

        image_paths = [Path(scenes_meta[s.scene_number]["image_path"]) for s in script.scenes]
        final_path = await compose_video(
            scenes=script.scenes,
            image_paths=image_paths,
            audio_data=audio_data,
            job_dir=job_dir,
            bgm_name=request.bgm_name,
            use_crossfade=request.use_crossfade,
            crossfade_duration=request.crossfade_duration,
            animated_clips=animated_clips,
        )

        description, hashtags = generate_metadata_from_script(script)
        final_url = f"/outputs/{job_id}/{Path(final_path).name}"
        jobs[job_id].update({
            "status": "completed", "video_path": str(final_path), "final_mp4_path": str(final_path),
            "download_url": final_url, "title": script.title,
            "description": description, "hashtags": hashtags,
            "animated_scenes": sorted(animated_clips.keys()),
        })

        yield SSEEvent(step=JobStep.COMPLETED, progress=100.0,
                       message=f"✅ 영상 완성! (움직인 장면: {sorted(animated_clips.keys()) or '없음'})",
                       result_url=final_url)

    except Exception as e:
        logger.exception("Manual phase 2 (render) failed: %s", e)
        jobs[job_id] = jobs.get(job_id, {"job_id": job_id})
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["error"] = str(e)
        yield SSEEvent(step=JobStep.FAILED, progress=0.0,
                       message="❌ 렌더링 실패", error=str(e))
