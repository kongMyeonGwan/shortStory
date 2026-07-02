import asyncio
import sys
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

# Ensure backend directory is in python path
backend_dir = Path(__file__).resolve().parent
sys.path.append(str(backend_dir))

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
)
logger = logging.getLogger("pipeline_simulation")

# Define mock responses
MOCK_SCRIPT_RESPONSE = """{
  "title": "Simulation Test Journey",
  "character_sheet": "[AS_CHILD]: A young boy in blue jeans and a white t-shirt. [AS_YOUNG_MAN]: A young man in green jacket. [AS_OLD_MAN]: An old man with white hair.",
  "scenes": [
    {
      "scene_number": 1,
      "narration": "모든 것을 **바쳤습니다**\\n\\n**남은 것은 없었지요**\\n\\n왜 모든 것을 **주었을까요**?",
      "image_prompt": "A Studio Ghibli inspired hand-drawn anime style. [CHARACTERS_IN_SCENE: AS_CHILD] A young boy playing under a lush green tree. [VISUAL_STATE: sunny day in forest]",
      "visual_tone": "emotional"
    },
    {
      "scene_number": 2,
      "narration": "시간이 흘러\\n\\n소년이 찾아와\\n\\n돈이 필요하다\\n\\n말하였죠",
      "image_prompt": "A Studio Ghibli inspired hand-drawn anime style. [CHARACTERS_IN_SCENE: AS_YOUNG_MAN] A young man picking apples. [VISUAL_STATE: apple tree with many apples]",
      "visual_tone": "neutral"
    },
    {
      "scene_number": 3,
      "narration": "노인이 된 소년은\\n\\n그루터기에 앉아\\n\\n**평화롭게**\\n\\n쉬었답니다",
      "image_prompt": "A Studio Ghibli inspired hand-drawn anime style. [CHARACTERS_IN_SCENE: AS_OLD_MAN] An old man sitting on a tree stump. [VISUAL_STATE: stump only, no branches, no trunk, no leaves]",
      "visual_tone": "emotional"
    }
  ]
}"""

async def mock_generate_scene_audio_with_timestamps(
    narration: str,
    scene_number: int,
    output_path: Path,
    voice_id: str = None,
    language: str = "ko",
):
    """Mock TTS generator: creates silent audio file and returns empty alignment."""
    from app.services.tts_generator import _generate_silence
    # We create a 4.0 second silent file for each scene
    _generate_silence(output_path, duration=4.0)
    return output_path, None

async def run_simulation():
    logger.info("==================================================")
    logger.info("STARTING END-TO-END AI VIDEO PIPELINE SIMULATION (A-Z)")
    logger.info("==================================================")

    # 1. Mock OpenAI client completions and images
    mock_chat_completion = MagicMock()
    mock_chat_completion.choices = [
        MagicMock(message=MagicMock(content=MOCK_SCRIPT_RESPONSE))
    ]
    
    mock_openai_client = MagicMock()
    mock_openai_client.chat.completions.create = AsyncMock(return_value=mock_chat_completion)
    
    # We mock image generate to raise an exception to trigger the fallback image creation!
    mock_openai_client.images.generate = AsyncMock(side_effect=Exception("DALL-E mock rate limit / safety trigger simulation"))

    # Imports to run
    from app.models import GenerateRequest
    from app.services.pipeline import run_pipeline
    from app.services.style_registry import VISUAL_STYLES

    # Using 'ghibli' style for visual consistency testing
    selected_style = "ghibli"
    logger.info(f"Target Visual Style: {selected_style}")
    
    if selected_style in VISUAL_STYLES:
        style_info = VISUAL_STYLES[selected_style]
        logger.info(f"Resolved Style Registry Info:")
        logger.info(f"  Name: {style_info['name_ko']}")
        logger.info(f"  Category: {style_info['category_ko']}")
        logger.info(f"  Prefix: {style_info['prefix'][:80]}...")
        logger.info(f"  Suffix: {style_info['suffix'][:80]}...")
        logger.info(f"  Is Animation: {style_info['is_animation']}")
    else:
        logger.warning(f"Style '{selected_style}' not found in registry!")

    request = GenerateRequest(
        topic="아낌없이 주는 나무",
        language="ko",
        duration_seconds=15,
        visual_style=selected_style
    )

    # Patch the AsyncOpenAI client constructor in script_generator and image_generator
    # Patch the generate_scene_audio_with_timestamps in tts_generator
    with patch("app.services.script_generator.client", mock_openai_client), \
         patch("app.services.image_generator.client", mock_openai_client), \
         patch("app.services.tts_generator.generate_scene_audio_with_timestamps", mock_generate_scene_audio_with_timestamps):
        
        logger.info("Executing run_pipeline orchestration...")
        job_id = None
        
        async for event in run_pipeline(request, voice_id="pNInz6obpgDQGcFmaJgB"):
            # Logging with pure ASCII to prevent Windows console encoding crashes
            logger.info(f"Progress event: step={event.step}, progress={event.progress}%, msg='{event.message}'")
            if event.step == "completed":
                job_id = event.result_url.split("/")[-2]

        logger.info("==================================================")
        logger.info("VERIFYING A-Z PIPELINE OUTPUTS AND METADATA")
        logger.info("==================================================")

        if job_id:
            logger.info(f"Pipeline finished successfully! Job ID: {job_id}")
            outputs_dir = Path("outputs") / job_id
            
            # Check files
            essence_file = outputs_dir / "essence_analysis.md"
            script_file = outputs_dir / "script.json"
            final_video = outputs_dir / "final.mp4"
            images_dir = outputs_dir / "images"
            tts_dir = outputs_dir / "audio"
            
            # Verify Essence Analysis
            if essence_file.exists():
                logger.info(f"PASS: Essence Analysis file created at: {essence_file}")
                # Print a small slice of essence file
                content = essence_file.read_text(encoding="utf-8")
                logger.info(f"  Essence Content Preview: {content[:100].replace(chr(10), ' ')}...")
            else:
                logger.error(f"FAIL: essence_analysis.md not found in {outputs_dir}")

            # Verify Script
            if script_file.exists():
                logger.info(f"PASS: Script file created at: {script_file}")
            else:
                logger.error(f"FAIL: script.json not found in {outputs_dir}")

            # Verify Images
            if images_dir.exists():
                images = list(images_dir.glob("*.png"))
                logger.info(f"PASS: Images directory contains {len(images)} images.")
                for img in sorted(images):
                    logger.info(f"  Image file: {img.name} (size: {img.stat().st_size} bytes)")
            else:
                logger.error(f"FAIL: images directory not found in {outputs_dir}")

            # Verify TTS Audios
            if tts_dir.exists():
                audios = list(tts_dir.glob("*.mp3"))
                logger.info(f"PASS: Audio directory contains {len(audios)} MP3 files.")
                for aud in sorted(audios):
                    logger.info(f"  Audio file: {aud.name} (size: {aud.stat().st_size} bytes)")
            else:
                logger.error(f"FAIL: audio directory not found in {outputs_dir}")

            # Verify Final Video
            if final_video.exists():
                logger.info(f"PASS: Final video generated at: {final_video.absolute()}")
                logger.info(f"  Video size: {final_video.stat().st_size / (1024*1024):.2f} MB")
            else:
                logger.error(f"FAIL: final.mp4 not found in {outputs_dir}")
        else:
            logger.error("FAIL: Pipeline did not yield a completed event.")

if __name__ == "__main__":
    asyncio.run(run_simulation())
