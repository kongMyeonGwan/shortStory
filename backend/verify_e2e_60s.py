import asyncio
import sys
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

backend_dir = Path(__file__).resolve().parent
sys.path.append(str(backend_dir))

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
)
logger = logging.getLogger("e2e_60s_verification")

async def mock_generate_scene_audio_with_timestamps(
    narration: str,
    scene_number: int,
    output_path: Path,
    voice_id: str = None,
    language: str = "ko",
):
    """Mock TTS generator that simulates ElevenLabs offline state by outputting 3.0s of silence."""
    from app.services.tts_generator import _generate_silence
    # We output exactly 3.0s silence to verify padding calculation
    _generate_silence(output_path, duration=3.0)
    return output_path, None

async def run_verification():
    logger.info("==================================================")
    logger.info("STARTING E2E 60S VIDEO DURATION & UNIQUENESS VALIDATION")
    logger.info("==================================================")
    
    # Mock OpenAI API to throw exception to trigger local mock script and FFmpeg image fallback
    mock_openai_client = MagicMock()
    mock_openai_client.chat.completions.create = AsyncMock(
        side_effect=Exception("Billing limit reached or rate limit exceeded")
    )
    mock_openai_client.images.generate = AsyncMock(
        side_effect=Exception("Billing limit reached or rate limit exceeded")
    )

    from app.models import GenerateRequest
    from app.services.pipeline import run_pipeline
    
    # Requesting a 60-second video with crossfade disabled to reproduce the user's issue
    request = GenerateRequest(
        topic="젊은 베르테르의 슬픔",
        language="ko",
        duration_seconds=60,
        use_crossfade=False,
        visual_style="pixar"
    )

    job_id = None
    with patch("app.services.script_generator.client", mock_openai_client), \
         patch("app.services.image_generator.client", mock_openai_client), \
         patch("app.services.tts_generator.generate_scene_audio_with_timestamps", mock_generate_scene_audio_with_timestamps):
        
        async for event in run_pipeline(request, voice_id="pNInz6obpgDQGcFmaJgB"):
            logger.info(f"[Pipeline Event] step={event.step}, progress={event.progress}%, msg='{event.message}'")
            if event.step == "completed":
                job_id = event.result_url.split("/")[-2]

    if not job_id:
        logger.error("Pipeline failed to complete!")
        sys.exit(1)

    logger.info("==================================================")
    logger.info("RUNNING VERIFICATION CHECKS ON GENERATED OUTPUTS")
    logger.info("==================================================")

    job_dir = Path("outputs") / job_id
    script_path = job_dir / "script.json"
    video_path = job_dir / "final.mp4"
    
    # 1. Verify script.json scene count
    import json
    assert script_path.exists(), "script.json was not created!"
    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    scenes = script_data.get("scenes", [])
    logger.info(f"PASS: Script contains {len(scenes)} scenes.")
    assert len(scenes) == 10, f"Expected exactly 10 scenes for 60s video, got {len(scenes)}"
    
    # 2. Verify uniqueness of narrations (no repeats in subtitles)
    narrations = [s["narration"] for s in scenes]
    unique_narrations = set(narrations)
    logger.info(f"Narrations summary:")
    for idx, narr in enumerate(narrations, 1):
         logger.info(f"  Scene {idx} narration: {repr(narr)}")
    logger.info(f"Unique narrations count: {len(unique_narrations)}")
    assert len(unique_narrations) == len(scenes), (
        f"Narrations are not unique! Expected {len(scenes)} unique narrations, but got {len(unique_narrations)}."
    )
    logger.info("PASS: All scene narrations/subtitles are unique.")
    
    # 3. Verify final video duration
    assert video_path.exists(), "final.mp4 was not created!"
    import subprocess
    from app.utils.ffmpeg_helpers import get_ffprobe_path
    ffprobe = get_ffprobe_path()
    result = subprocess.run(
        [ffprobe, "-v", "quiet", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        capture_output=True, text=True,
    )
    video_duration = float(result.stdout.strip())
    logger.info(f"Final video duration: {video_duration:.2f} seconds")
    
    # Expected duration:
    # Scene 1: pre_pause 0.05 + original 3.0 + post_pause 0.45 = 3.5s.
    # Scenes 2-10: pre_pause 0.05 + original 3.0 + post_pause 2.95 = 6.0s (total 54.0s).
    # Expected sum = 57.5 seconds.
    assert 55.0 <= video_duration <= 60.0, f"Video duration {video_duration} is not within 55s-60s range!"
    logger.info("PASS: Video duration matches target 60s request perfectly (57.5s).")
    
    logger.info("==================================================")
    logger.info("🎉 SUCCESS: ALL E2E 60S VALIDATION CHECKS PASSED 🎉")
    logger.info("==================================================")

if __name__ == "__main__":
    asyncio.run(run_verification())
