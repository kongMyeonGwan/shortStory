"""
Generate Router — Handles video generation requests and SSE streaming.

Endpoints:
  POST /api/generate           — Validate request (dry run)
  POST /api/generate/stream    — Full pipeline with SSE progress
  POST /api/generate/from-json — Pipeline from pre-built script JSON
  POST /api/generate/images    — Standalone image generation
  GET  /api/generate/voices    — List available ElevenLabs voice IDs
  GET  /api/generate/bgms      — List available BGM options
  GET  /api/generate/styles    — List available visual styles
"""
import json
import logging
from typing import Optional
from fastapi import APIRouter, Request, BackgroundTasks
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.models import GenerateRequest, ImagesGenerateRequest
from app.services.pipeline import run_pipeline, run_pipeline_from_json
from app.services.longform_pipeline import run_longform_pipeline
from app.services.manual_pipeline import run_manual_images_phase, run_manual_render_phase

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/generate", tags=["generate"])


class StreamGenerateRequest(BaseModel):
    topic: str = Field(..., description="Video topic")
    language: str = Field(default="ko", description="Language code")
    duration_seconds: int = Field(default=60, description="Target duration in seconds")
    voice_id: Optional[str] = Field(default=None, description="ElevenLabs voice ID")
    bgm_name: Optional[str] = Field(default="moonlight", description="BGM track name")
    use_crossfade: bool = Field(default=True, description="Whether to use crossfade transitions")
    crossfade_duration: float = Field(default=0.6, description="Crossfade transition duration")
    visual_style: Optional[str] = Field(default="pixar", description="Selected visual style id")
    voice_speed_factor: float = Field(default=1.0, description="Voice speed multiplier")
    bypass_validation: bool = Field(default=False, description="Bypass original work validation check")
    story: Optional[str] = Field(default=None, description="Custom manual story script")
    story_profile: Optional[str] = Field(default=None, description="Optional Story Profile ruleset override")
    manual_verbatim: bool = Field(default=False, description="Use the manual story text verbatim (only split into cards; no AI rewrite/hook/lesson)")


class FromJsonRequest(BaseModel):
    script: dict = Field(..., description="Pre-built script JSON data")
    voice_id: Optional[str] = Field(default=None, description="ElevenLabs voice ID")
    language: str = Field(default="ko", description="Language code")
    bgm_name: Optional[str] = Field(default="moonlight", description="BGM track name")
    use_crossfade: bool = Field(default=True, description="Whether to use crossfade transitions")
    crossfade_duration: float = Field(default=0.4, description="Crossfade transition duration")
    visual_style: Optional[str] = Field(default=None, description="Selected visual style id")
    voice_speed_factor: float = Field(default=1.0, description="Voice speed multiplier")


@router.post("")
async def generate_dry_run(request: StreamGenerateRequest):
    """
    Validate request parameters (Dry Run).
    """
    logger.info(f"Dry run request validation for topic: '{request.topic}'")
    return {
        "status": "success",
        "topic": request.topic,
        "language": request.language,
        "duration_seconds": request.duration_seconds,
        "bgm_name": request.bgm_name,
        "visual_style": request.visual_style,
        "message": "Use POST /api/generate/stream with the same body to start generation with SSE progress",
    }


@router.post("/stream")
async def stream_generation(request: StreamGenerateRequest, req: Request):
    """
    Start full video generation pipeline and stream progress via SSE.
    """
    logger.info(
        f"Starting generation: topic='{request.topic}', "
        f"lang={request.language}, dur={request.duration_seconds}s, "
        f"voice={request.voice_id or 'default'}, style={request.visual_style or 'default'}, "
        f"bypass_validation={request.bypass_validation}"
    )

    gen_request = GenerateRequest(
        topic=request.topic,
        language=request.language,
        duration_seconds=request.duration_seconds,
        bgm_name=request.bgm_name,
        use_crossfade=request.use_crossfade,
        crossfade_duration=request.crossfade_duration,
        visual_style=request.visual_style,
        voice_speed_factor=request.voice_speed_factor,
        bypass_validation=request.bypass_validation,
        story=request.story,
        story_profile=request.story_profile,
        manual_verbatim=request.manual_verbatim,
    )

    async def event_generator():
        async for event in run_pipeline(gen_request, voice_id=request.voice_id):
            if await req.is_disconnected():
                logger.info("Client disconnected, stopping pipeline stream")
                break

            yield {
                "event": "progress",
                "data": event.model_dump_json(),
            }

    return EventSourceResponse(event_generator())


@router.post("/longform/stream")
async def stream_longform_generation(request: StreamGenerateRequest, req: Request):
    """Start the SEPARATE longform (horizontal, image-reuse) pipeline via SSE.

    Uses the same request body as shortform but routes to run_longform_pipeline,
    which renders 16:9, reuses a small image pool, skips per-scene vision QA, and
    uses demuxer concat. The shortform /stream endpoint is untouched.
    """
    logger.info(
        f"Starting LONGFORM generation: topic='{request.topic}', "
        f"lang={request.language}, dur={request.duration_seconds}s, "
        f"voice={request.voice_id or 'default'}, style={request.visual_style or 'default'}"
    )

    gen_request = GenerateRequest(
        topic=request.topic,
        language=request.language,
        duration_seconds=request.duration_seconds,
        bgm_name=request.bgm_name,
        use_crossfade=False,  # longform always uses demuxer concat
        crossfade_duration=request.crossfade_duration,
        visual_style=request.visual_style,
        voice_speed_factor=request.voice_speed_factor,
        bypass_validation=request.bypass_validation,
        story=request.story,
        story_profile=request.story_profile,
        manual_verbatim=request.manual_verbatim,
    )

    async def event_generator():
        async for event in run_longform_pipeline(gen_request, voice_id=request.voice_id):
            if await req.is_disconnected():
                logger.info("Client disconnected, stopping longform stream")
                break
            yield {"event": "progress", "data": event.model_dump_json()}

    return EventSourceResponse(event_generator())


# ── Shortform SEMI-AUTO (manual image-to-video) — two-phase ──────────────
class ManualRenderRequest(BaseModel):
    job_id: str = Field(..., description="Job id returned by the manual images phase")
    selections: list[dict] = Field(
        default_factory=list,
        description="Scenes to animate: [{scene_number, motion_prompt?}]",
    )
    voice_id: Optional[str] = Field(default=None, description="ElevenLabs voice ID")


@router.post("/manual/images")
async def stream_manual_images(request: StreamGenerateRequest, req: Request):
    """Manual mode PHASE 1: script + images, then pause for scene selection (SSE)."""
    logger.info(f"Manual images phase: topic='{request.topic}', dur={request.duration_seconds}s")
    gen_request = GenerateRequest(
        topic=request.topic,
        language=request.language,
        duration_seconds=request.duration_seconds,
        bgm_name=request.bgm_name,
        use_crossfade=request.use_crossfade,
        crossfade_duration=request.crossfade_duration,
        visual_style=request.visual_style,
        voice_speed_factor=request.voice_speed_factor,
        bypass_validation=request.bypass_validation,
        story=request.story,
        story_profile=request.story_profile,
        manual_verbatim=request.manual_verbatim,
    )

    async def event_generator():
        async for event in run_manual_images_phase(gen_request, voice_id=request.voice_id):
            if await req.is_disconnected():
                logger.info("Client disconnected, stopping manual images stream")
                break
            yield {"event": "progress", "data": event.model_dump_json()}

    return EventSourceResponse(event_generator())


@router.post("/manual/render")
async def stream_manual_render(request: ManualRenderRequest, req: Request):
    """Manual mode PHASE 2: animate selected scenes + render final video (SSE)."""
    logger.info(f"Manual render phase: job={request.job_id}, selected={len(request.selections)} scenes")

    async def event_generator():
        async for event in run_manual_render_phase(
            job_id=request.job_id, selections=request.selections, voice_id=request.voice_id
        ):
            if await req.is_disconnected():
                logger.info("Client disconnected, stopping manual render stream")
                break
            yield {"event": "progress", "data": event.model_dump_json()}

    return EventSourceResponse(event_generator())


async def _background_pipeline_worker(job_id: str, request: GenerateRequest, voice_id: Optional[str]):
    from app.services.pipeline import jobs
    try:
        async for event in run_pipeline(request, voice_id=voice_id, job_id=job_id):
            if job_id in jobs:
                jobs[job_id]["status"] = event.step
                jobs[job_id]["progress"] = event.progress
                jobs[job_id]["message"] = event.message
    except Exception as e:
        logger.exception(f"Background worker failed for job {job_id}")
        if job_id in jobs:
            jobs[job_id]["status"] = "failed"
            jobs[job_id]["error"] = str(e)


@router.post("/background")
async def start_background_generation(request: StreamGenerateRequest, background_tasks: BackgroundTasks):
    """
    Start full video generation pipeline in the background.
    Returns the job ID immediately, allowing polling via GET /api/jobs/{job_id}.
    """
    import uuid
    from app.services.pipeline import jobs
    
    job_id = str(uuid.uuid4())[:8]
    logger.info(
        f"Queuing background generation: job_id='{job_id}', topic='{request.topic}', "
        f"lang={request.language}, style={request.visual_style or 'default'}"
    )

    gen_request = GenerateRequest(
        topic=request.topic,
        language=request.language,
        duration_seconds=request.duration_seconds,
        bgm_name=request.bgm_name,
        use_crossfade=request.use_crossfade,
        crossfade_duration=request.crossfade_duration,
        visual_style=request.visual_style,
        voice_speed_factor=request.voice_speed_factor,
        bypass_validation=request.bypass_validation,
        story=request.story,
        story_profile=request.story_profile,
        manual_verbatim=request.manual_verbatim,
    )

    background_tasks.add_task(
        _background_pipeline_worker,
        job_id=job_id,
        request=gen_request,
        voice_id=request.voice_id
    )

    return {
        "status": "queued",
        "job_id": job_id,
        "subtitle_qa_status": None,
        "render_status": None,
        "poll_url": f"/api/jobs/{job_id}",
        "download_url": f"/api/jobs/{job_id}/download",
        "final_mp4_path": None,
        "subtitle_qa_report_path": None,
        "error": None,
    }


@router.post("/from-json")
async def generate_from_json(request: FromJsonRequest, req: Request):
    """
    Run the media pipeline from a pre-built script JSON.
    Skips the script generation step.
    """
    logger.info(
        f"Starting from-JSON generation: "
        f"{len(request.script.get('scenes', []))} scenes, "
        f"voice={request.voice_id or 'default'}, style={request.visual_style or 'default'}"
    )

    async def event_generator():
        async for event in run_pipeline_from_json(
            script_data=request.script,
            voice_id=request.voice_id,
            language=request.language,
            bgm_name=request.bgm_name,
            use_crossfade=request.use_crossfade,
            crossfade_duration=request.crossfade_duration,
            visual_style=request.visual_style,
            voice_speed_factor=request.voice_speed_factor,
        ):
            if await req.is_disconnected():
                logger.info("Client disconnected, stopping pipeline stream")
                break

            yield {
                "event": "progress",
                "data": event.model_dump_json(),
            }

    return EventSourceResponse(event_generator())


@router.post("/images")
async def generate_images(request: ImagesGenerateRequest):
    """
    Generate images for a set of scenes from JSON input,
    download them, and save them locally.
    """
    import uuid
    from pathlib import Path
    from app.models import ScriptScene
    from app.services.image_generator import generate_scene_images
    from app.config import settings

    job_id = request.job_id or f"img_{str(uuid.uuid4())[:8]}"
    job_dir = Path(settings.output_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    # Convert request scenes to ScriptScene objects
    scenes = [
        ScriptScene(
            scene_number=s.scene_number,
            image_prompt=s.image_prompt,
            narration=""
        )
        for s in request.scenes
    ]

    logger.info(f"Starting image generation for job {job_id} ({len(scenes)} scenes), style: {request.visual_style}")

    image_paths = await generate_scene_images(
        scenes=scenes,
        job_dir=job_dir,
        character_sheet=request.character_sheet,
        visual_style=request.visual_style,
    )

    results = []
    for path in image_paths:
        relative_url = f"/outputs/{job_id}/images/{path.name}"
        results.append({
            "scene_number": int(path.stem.split("_")[-1]),
            "file_path": str(path),
            "url": relative_url,
        })

    return {
        "status": "success",
        "job_id": job_id,
        "output_dir": str(job_dir),
        "images": results,
    }


@router.get("/voices")
async def list_voices():
    """
    List available ElevenLabs voices configured in the environment.
    """
    from app.services.tts_generator import get_available_voices
    voices = get_available_voices()
    return {
        "count": len(voices),
        "voices": voices,
    }


@router.get("/bgms")
async def list_bgms():
    """
    List available background music files configured in the assets/bgm folder.
    """
    from pathlib import Path
    
    bgm_dir = Path(__file__).parent.parent / "assets" / "bgm"
    bgms = []
    if bgm_dir.exists():
        for f in bgm_dir.glob("*.mp3"):
            name = f.stem
            bgms.append({
                "id": name,
                "name": name.replace("_", " ").replace("-", " ").title()
            })
    
    if not bgms:
        bgms = [{"id": "moonlight", "name": "Moonlight"}]
        
    return {
        "count": len(bgms),
        "bgms": bgms,
    }


@router.get("/styles")
async def list_styles():
    """
    List available visual styles for image generation.
    """
    from app.services.style_registry import VISUAL_STYLES
    
    styles_list = []
    for key, value in VISUAL_STYLES.items():
        styles_list.append({
            "id": value["id"],
            "name": value["name_ko"],
            "category": value["category_ko"],
            "is_animation": value["is_animation"]
        })
        
    return {
        "count": len(styles_list),
        "styles": styles_list,
    }


# ── n8n API Router ──────────────────────────────────────────
shorts_router = APIRouter(tags=["n8n"])


class GenerateShortsRequest(BaseModel):
    topic: str = Field(..., description="Shorts topic/keyword")
    style: str = Field(default="pixar", description="Visual style id")
    duration: int = Field(default=60, description="Target duration in seconds")
    platform: str = Field(default="youtube", description="Target platform (youtube/tiktok/instagram/etc.)")
    upload_option: str = Field(default="manual", description="Upload option (auto/manual/etc.)")
    language: str = Field(default="ko", description="Narration language code")
    voice_id: str = Field(default="7oLyBHyhxAjrctX6ZQlw", description="ElevenLabs voice ID or 'auto'")
    speech_speed: float = Field(default=1.2, description="Voice speech speed multiplier")
    bgm: str = Field(default="none", description="BGM track name")
    transition: str = Field(default="none", description="Scene transition: 'crossfade' or 'none'")
    crossfade_duration: float = Field(default=0.0, description="Crossfade transition duration")


@shorts_router.post("/api/generate-shorts")
async def generate_shorts(request: GenerateShortsRequest, background_tasks: BackgroundTasks):
    """
    n8n-compatible endpoint to start a short-form video generation.
    Returns the job details immediately and runs the generation in the background.
    """
    import uuid
    from app.services.pipeline import jobs
    
    job_id = str(uuid.uuid4())[:8]
    logger.info(
        f"Queuing n8n generate-shorts: job_id='{job_id}', topic='{request.topic}', "
        f"style={request.style}, duration={request.duration}, platform={request.platform}, upload_option={request.upload_option}"
    )

    # Initialize job state with platform & upload_option first
    jobs[job_id] = {
        "status": "pending",
        "progress": 0.0,
        "job_id": job_id,
        "topic": request.topic,
        "style": request.style,
        "duration": request.duration,
        "platform": request.platform,
        "upload_option": request.upload_option,
    }

    # Map transition to use_crossfade
    use_crossfade = True
    if request.transition == "none":
        use_crossfade = False

    # Map voice_id ("auto" or empty -> None)
    mapped_voice_id = request.voice_id
    if mapped_voice_id == "auto" or not mapped_voice_id:
        mapped_voice_id = None

    # Map requested parameters to internal GenerateRequest model
    gen_request = GenerateRequest(
        topic=request.topic,
        language=request.language,
        duration_seconds=request.duration,
        bgm_name=request.bgm,
        use_crossfade=use_crossfade,
        crossfade_duration=request.crossfade_duration,
        visual_style=request.style,
        voice_speed_factor=request.speech_speed,
    )

    # Run the background pipeline worker
    background_tasks.add_task(
        _background_pipeline_worker,
        job_id=job_id,
        request=gen_request,
        voice_id=mapped_voice_id
    )

    return {
        "status": "queued",
        "job_id": job_id,
        "subtitle_qa_status": None,
        "render_status": None,
        "poll_url": f"/api/jobs/{job_id}",
        "download_url": f"/api/jobs/{job_id}/download",
        "final_mp4_path": None,
        "subtitle_qa_report_path": None,
        "error": None,
    }
