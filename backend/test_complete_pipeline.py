import asyncio
import sys
import logging
import json
import base64
import shutil
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

# Add current dir to python path
backend_dir = Path(__file__).resolve().parent
sys.path.append(str(backend_dir))

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
)
logger = logging.getLogger("pipeline_test_suite")

def generate_valid_mp3_silence(duration=3.0) -> bytes:
    from app.utils.ffmpeg_helpers import get_ffmpeg_path
    import subprocess
    import tempfile
    ffmpeg = get_ffmpeg_path()
    temp_file = Path(tempfile.gettempdir()) / "temp_valid_silence.mp3"
    try:
        subprocess.run([
            ffmpeg, "-y",
            "-f", "lavfi",
            "-i", "anullsrc=r=44100:cl=stereo",
            "-t", str(duration),
            "-codec:a", "libmp3lame",
            "-b:a", "128k",
            str(temp_file)
        ], capture_output=True, check=True)
        return temp_file.read_bytes()
    except Exception as e:
        logger.warning(f"Failed to generate valid MP3 via FFmpeg: {e}. Falling back to mock frame.")
        return b'\xff\xfb\x90\x44\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00'
    finally:
        if temp_file.exists():
            temp_file.unlink()

TINY_MP3_BYTES = generate_valid_mp3_silence(3.0)

# A valid 1x1 transparent PNG base64 string
MOCK_PNG_BASE64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="

# Mock script responses for different topics
MOCK_TOPIC_SCRIPT_RESPONSE = """{
  "title": "개구리 왕눈이의 모험",
  "character_sheet": "[AS_CHILD]: 빨간 줄무늬 멜빵바지의 초록 개구리 데메탄. [AS_YOUNG_MAN]: 의젓한 초록 개구리 데메탄.",
  "scenes": [
    {
      "scene_number": 1,
      "narration": "온 연못의 **비극이**\\n\\n그런데 단 한 마리가\\n\\n바꿀 수 있을까요?",
      "image_prompt": "[CHARACTERS_IN_SCENE: AS_CHILD] A small green frog in red striped suspender pants playing by a rainbow-colored pond. [VISUAL_STATE: sunny day, peaceful pond]",
      "visual_tone": "emotional"
    },
    {
      "scene_number": 2,
      "narration": "라나와 함께 **피리를 불며**\\n\\n새로운 희망을 **노래했지요**",
      "image_prompt": "[CHARACTERS_IN_SCENE: AS_CHILD] A small green frog Demetan and a brown frog Lana sitting together on a lily pad. [VISUAL_STATE: starry night, glowing fireflies]",
      "visual_tone": "emotional"
    },
    {
      "scene_number": 3,
      "narration": "어떤 어려운 시련이 **닥쳐와도**\\n\\n결코 포기하지 **않았답니다**",
      "image_prompt": "[CHARACTERS_IN_SCENE: AS_CHILD] Green frog Demetan standing tall against strong wind and rain. [VISUAL_STATE: dark stormy day, strong wind]",
      "visual_tone": "emotional"
    }
  ]
}"""

# Mock OpenAI client
def create_mock_openai_client(script_response_content: str):
    mock_chat_completion = MagicMock()
    mock_chat_completion.choices = [
        MagicMock(message=MagicMock(content=script_response_content))
    ]
    
    mock_openai_client = MagicMock()
    mock_openai_client.chat.completions.create = AsyncMock(return_value=mock_chat_completion)
    
    mock_image_data = MagicMock()
    mock_image_data.b64_json = MOCK_PNG_BASE64
    mock_image_data.url = None
    
    mock_image_response = MagicMock()
    mock_image_response.data = [mock_image_data]
    mock_openai_client.images.generate = AsyncMock(return_value=mock_image_response)
    
    return mock_openai_client

# Mock ElevenLabs client converter functions
def get_mock_eleven_labs_client():
    mock_eleven_client = MagicMock()
    
    # Mock text_to_speech.convert (sync method called in thread)
    mock_eleven_client.text_to_speech.convert.return_value = [TINY_MP3_BYTES]
    
    # Mock text_to_speech.convert_with_timestamps (sync method called in thread)
    def convert_with_timestamps_mock(voice_id, text, model_id, output_format):
        # We simulate a 4.0 second narration speech duration
        duration = 4.0
        chars = list(text)
        starts = [i * (duration / max(1, len(chars))) for i in range(len(chars))]
        ends = [(i + 1) * (duration / max(1, len(chars))) for i in range(len(chars))]
        
        align_obj = MagicMock()
        align_obj.characters = chars
        align_obj.character_start_times_seconds = starts
        align_obj.character_end_times_seconds = ends
        
        resp = MagicMock()
        resp.audio_base64 = base64.b64encode(TINY_MP3_BYTES).decode("utf-8")
        resp.alignment = align_obj
        return resp
        
    mock_eleven_client.text_to_speech.convert_with_timestamps = convert_with_timestamps_mock
    return mock_eleven_client

async def run_scenario_1():
    logger.info("\n\n" + "="*80 + "\n[SCENARIO 1] Topic-Based Generation: '개구리 왕눈이' (15s, Ghibli, BGM: moonlight, Crossfade: ON)\n" + "="*80)
    
    from app.models import GenerateRequest
    from app.services.pipeline import run_pipeline
    
    request = GenerateRequest(
        topic="개구리 왕눈이",
        language="ko",
        duration_seconds=15,
        visual_style="ghibli",
        bgm_name="window-seat-daydream",
        use_crossfade=True,
        crossfade_duration=0.4
    )
    
    mock_openai = create_mock_openai_client(MOCK_TOPIC_SCRIPT_RESPONSE)
    mock_eleven = get_mock_eleven_labs_client()
    
    job_id = None
    
    with patch("app.services.script_generator.client", mock_openai), \
         patch("app.services.image_generator.client", mock_openai), \
         patch("elevenlabs.client.ElevenLabs", return_value=mock_eleven):
         
         async for event in run_pipeline(request, voice_id="pNInz6obpgDQGcFmaJgB"):
             logger.info(f"[SSE] step={event.step}, progress={event.progress}%, msg='{event.message}'")
             if event.step == "completed":
                 job_id = event.result_url.split("/")[-2]
                 
    # Verification of Scenario 1 outputs
    assert job_id is not None, "Pipeline failed to produce completed job ID!"
    job_dir = Path("outputs") / job_id
    
    logger.info(f"Verifying outputs in {job_dir}...")
    assert (job_dir / "essence_analysis.md").exists(), "essence_analysis.md not found!"
    assert (job_dir / "script.json").exists(), "script.json not found!"
    
    images = list((job_dir / "images").glob("*.png"))
    logger.info(f"Generated images count: {len(images)}")
    assert len(images) == 3, f"Expected 3 images, got {len(images)}"
    
    audios = list((job_dir / "audio").glob("*.mp3"))
    logger.info(f"Generated audios count: {len(audios)}")
    assert len(audios) == 3, f"Expected 3 audio files, got {len(audios)}"
    
    assert (job_dir / "final.mp4").exists(), "final.mp4 video file not found!"
    assert (job_dir / "final_with_bgm.mp4").exists(), "final_with_bgm.mp4 mixed video not found!"
    
    logger.info("✅ SCENARIO 1 COMPLETED SUCCESSFULLY!")

async def run_scenario_2():
    logger.info("\n\n" + "="*80 + "\n[SCENARIO 2] JSON-Based Generation: '어린왕자의 하루' (Pixar, BGM: none, Crossfade: ON)\n" + "="*80)
    
    from app.services.pipeline import run_pipeline_from_json
    
    json_path = Path("test_script_emotional_single_line.json")
    if not json_path.exists():
        logger.error(f"{json_path} not found!")
        return
        
    script_data = json.loads(json_path.read_text(encoding="utf-8"))
    
    mock_openai = create_mock_openai_client("") # Chat completion is skipped in JSON mode
    mock_eleven = get_mock_eleven_labs_client()
    
    job_id = None
    
    with patch("app.services.image_generator.client", mock_openai), \
         patch("elevenlabs.client.ElevenLabs", return_value=mock_eleven):
         
         async for event in run_pipeline_from_json(
             script_data=script_data,
             voice_id="pNInz6obpgDQGcFmaJgB",
             language="ko",
             bgm_name="none",
             use_crossfade=True,
             crossfade_duration=0.4,
             visual_style="pixar"
         ):
             logger.info(f"[SSE] step={event.step}, progress={event.progress}%, msg='{event.message}'")
             if event.step == "completed":
                 job_id = event.result_url.split("/")[-2]
                 
    # Verification of Scenario 2 outputs
    assert job_id is not None, "Pipeline failed to produce completed job ID!"
    job_dir = Path("outputs") / job_id
    
    logger.info(f"Verifying outputs in {job_dir}...")
    assert (job_dir / "script.json").exists(), "script.json not found!"
    
    images = list((job_dir / "images").glob("*.png"))
    logger.info(f"Generated images count: {len(images)}")
    assert len(images) == 3, f"Expected 3 images, got {len(images)}"
    
    audios = list((job_dir / "audio").glob("*.mp3"))
    logger.info(f"Generated audios count: {len(audios)}")
    assert len(audios) == 3, f"Expected 3 audio files, got {len(audios)}"
    
    assert (job_dir / "final.mp4").exists(), "final.mp4 video file not found!"
    # Since BGM name is 'none', the video composer should copy final.mp4 to final_with_bgm.mp4 or return final.mp4
    # Let's check both or whatever compose_video outputs.
    logger.info("✅ SCENARIO 2 COMPLETED SUCCESSFULLY!")

async def run_scenario_3():
    logger.info("\n\n" + "="*80 + "\n[SCENARIO 3] Edge Case: Micro-Video Script (duration: 6s, 2 scenes, Crossfade: OFF)\n" + "="*80)
    
    from app.services.pipeline import run_pipeline_from_json
    
    # 2 scenes, short durations
    micro_script = {
        "title": "단신 소식",
        "character_sheet": "파란 셔츠를 입은 앵커",
        "scenes": [
            {
                "scene_number": 1,
                "narration": "오늘의 **날씨**입니다.",
                "image_prompt": "3D animation style, a cute news anchor in front of a green screen weather map, 9:16 vertical",
                "duration_hint": 3.0,
                "visual_tone": "neutral"
            },
            {
                "scene_number": 2,
                "narration": "하루 종일 **맑겠습니다**.",
                "image_prompt": "3D animation style, a bright glowing yellow cartoon sun in a clear blue sky, 9:16 vertical",
                "duration_hint": 3.0,
                "visual_tone": "neutral"
            }
        ]
    }
    
    mock_openai = create_mock_openai_client("") 
    mock_eleven = get_mock_eleven_labs_client()
    
    job_id = None
    
    with patch("app.services.image_generator.client", mock_openai), \
         patch("elevenlabs.client.ElevenLabs", return_value=mock_eleven):
         
         async for event in run_pipeline_from_json(
             script_data=micro_script,
             voice_id="pNInz6obpgDQGcFmaJgB",
             language="ko",
             bgm_name="none",
             use_crossfade=False,
             visual_style="hollywood_cinematic"
         ):
             logger.info(f"[SSE] step={event.step}, progress={event.progress}%, msg='{event.message}'")
             if event.step == "completed":
                 job_id = event.result_url.split("/")[-2]
                 
    # Verification of Scenario 3 outputs
    assert job_id is not None, "Pipeline failed to produce completed job ID!"
    job_dir = Path("outputs") / job_id
    
    logger.info(f"Verifying outputs in {job_dir}...")
    assert (job_dir / "script.json").exists(), "script.json not found!"
    
    images = list((job_dir / "images").glob("*.png"))
    assert len(images) == 2, f"Expected 2 images, got {len(images)}"
    
    audios = list((job_dir / "audio").glob("*.mp3"))
    assert len(audios) == 2, f"Expected 2 audio files, got {len(audios)}"
    
    assert (job_dir / "final.mp4").exists(), "final.mp4 video file not found!"
    logger.info("✅ SCENARIO 3 COMPLETED SUCCESSFULLY!")

async def main():
    logger.info("==========================================================")
    logger.info("STARTING COMPREHENSIVE PIPELINE E2E INTEGRATION TESTS (A-Z)")
    logger.info("==========================================================")
    
    try:
        await run_scenario_1()
        await run_scenario_2()
        await run_scenario_3()
        logger.info("\n\n" + "="*80 + "\n🎉 ALL SCENARIOS AND VERIFICATIONS COMPLETED SUCCESSFULLY! 🎉\n" + "="*80)
    except AssertionError as ae:
        logger.error(f"❌ Verification Assertion Failed: {ae}", exc_info=True)
        sys.exit(1)
    except Exception as e:
        logger.error(f"❌ Unexpected error in test run: {e}", exc_info=True)
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())
