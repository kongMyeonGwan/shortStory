"""
TTS Generator — Uses ElevenLabs API to generate narration audio
for each scene, then measures durations for video timing.

Key features:
  • Supports multiple voice IDs from .env (ELEVENLABS_VOICE_IDS)
  • Automatic audio duration measurement via mutagen
  • Sequential generation to preserve voice consistency
  • voice_id parameter for per-request voice selection
"""
from __future__ import annotations
import asyncio
import logging
from pathlib import Path
from elevenlabs.client import AsyncElevenLabs
from mutagen.mp3 import MP3
from app.config import settings

logger = logging.getLogger(__name__)

# Language → Voice ID mapping for ElevenLabs
VOICE_MAP = {
    "ko": "pNInz6obpgDQGcFmaJgB",   # Adam (multilingual, works well with Korean)
    "en": "pNInz6obpgDQGcFmaJgB",   # Adam (English native)
    "ja": "pNInz6obpgDQGcFmaJgB",   # Adam (multilingual)
    "zh": "pNInz6obpgDQGcFmaJgB",   # Adam (multilingual)
}


def _get_client() -> AsyncElevenLabs:
    return AsyncElevenLabs(api_key=settings.elevenlabs_api_key)


def get_voice_for_language(language: str) -> str:
    """Get the appropriate voice ID for a given language code."""
    if settings.elevenlabs_voice_id and settings.elevenlabs_voice_id != "pNInz6obpgDQGcFmaJgB":
        return settings.elevenlabs_voice_id
    return VOICE_MAP.get(language, VOICE_MAP["en"])


def _prepare_clean_narration(narration: str) -> str:
    """
    Clean formatting tags, split by newlines, and ensure proper punctuation
    for natural pauses in ElevenLabs TTS.
    """
    if not narration:
        return ""
        
    # Split by both double newlines and single newlines to find cards/lines
    raw_lines = [line.strip() for line in narration.replace("**", "").split("\n") if line.strip()]
    
    punctuated_lines = []
    for line in raw_lines:
        if not line:
            continue
        # If the line doesn't end with a punctuation mark (., ?, !, , , ~, ;, :), append a comma for a short breath pause
        if line[-1] not in (".", ",", "?", "!", "~", ";", ":"):
            punctuated_lines.append(line + ",")
        else:
            punctuated_lines.append(line)
            
    # Remove trailing comma from the very last line if we appended one
    if punctuated_lines and punctuated_lines[-1].endswith(","):
        orig_last_char = raw_lines[-1][-1]
        if orig_last_char not in (".", ",", "?", "!", "~", ";", ":"):
            punctuated_lines[-1] = punctuated_lines[-1][:-1]
            
    return " ".join(punctuated_lines)



def get_available_voices() -> list[dict]:
    """
    Parse ELEVENLABS_VOICE_IDS from env and return as a list of dicts:
    [{"name": "철수", "id": "cBOtnpVZNlQ5VJygXGB8"}, ...]
    """
    import os
    raw = os.getenv("ELEVENLABS_VOICE_IDS", "")
    if not raw:
        return [{"name": "기본 성우", "id": get_voice_for_language("ko")}]

    voices = []
    for i, entry in enumerate(raw.split(",")):
        entry = entry.strip()
        if not entry:
            continue
        if ":" in entry:
            name, vid = entry.split(":", 1)
            voices.append({"name": name.strip(), "id": vid.strip()})
        else:
            voices.append({"name": f"Voice #{i+1}", "id": entry})
    return voices


def get_available_voice_ids() -> list[str]:
    """Parse ELEVENLABS_VOICE_IDS and return only the raw voice IDs as a list of strings."""
    return [v["id"] for v in get_available_voices()]


async def generate_scene_audio(
    narration: str,
    scene_number: int,
    output_path: Path,
    voice_id: str = None,
    language: str = "ko",
) -> Path:
    """
    Generate TTS audio for a single scene narration.

    Args:
        narration: Text to convert to speech
        scene_number: Scene number for logging
        output_path: Where to save the MP3 file
        voice_id: ElevenLabs voice ID (defaults to settings/language map)
        language: Language code for voice selection

    Returns:
        Path to saved MP3 file
    """
    if not narration or not narration.strip():
        logger.warning(f"Scene {scene_number} has empty narration — generating silence")
        # Generate a short silence file
        _generate_silence(output_path, duration=2.0)
        return output_path

    # Clean formatting tags and ensure natural pauses between cards
    clean_narration = _prepare_clean_narration(narration)

    if not clean_narration:
        logger.warning(f"Scene {scene_number} has empty clean narration — generating silence")
        _generate_silence(output_path, duration=2.0)
        return output_path

    # Zero-cost test mode: emit length-proportional silence instead of calling the
    # paid TTS API. Duration tracks text length so subtitle/scene timing stays sane.
    if settings.use_mock_apis:
        _generate_silence(output_path, duration=_mock_tts_duration(clean_narration, language))
        logger.info(f"[MOCK] scene {scene_number} silent narration → {output_path}")
        return output_path

    voice = voice_id if (voice_id and voice_id != "auto" and voice_id != "default") else get_voice_for_language(language)

    logger.info(f"Generating TTS for scene {scene_number} (voice={voice[:8]}...): '{clean_narration[:50]}...'")

    try:
        def _call_tts():
            from elevenlabs.client import ElevenLabs
            client_sync = ElevenLabs(api_key=settings.elevenlabs_api_key)
            audio = client_sync.text_to_speech.convert(
                voice_id=voice,
                text=clean_narration,
                model_id=settings.tts_model,
                output_format="mp3_44100_128",
            )
            audio_bytes = b""
            for chunk in audio:
                audio_bytes += chunk
            return audio_bytes

        audio_bytes = await asyncio.to_thread(_call_tts)

        if not audio_bytes:
            raise ValueError("ElevenLabs returned empty audio data")

        output_path.write_bytes(audio_bytes)
        logger.info(f"Saved scene {scene_number} audio → {output_path} ({len(audio_bytes):,} bytes)")

    except Exception as e:
        logger.error(f"TTS failed for scene {scene_number}: {e}")
        logger.info("Generating silence as fallback")
        _generate_silence(output_path, duration=3.0)

    return output_path


async def generate_scene_audio_with_timestamps(
    narration: str,
    scene_number: int,
    output_path: Path,
    voice_id: str = None,
    language: str = "ko",
) -> tuple[Path, dict | None]:
    """
    Generate TTS audio for a single scene narration along with character-level alignment/timestamps.

    Returns:
        tuple of (Path to saved MP3 file, alignment_data_dict or None)
    """
    if not narration or not narration.strip():
        logger.warning(f"Scene {scene_number} has empty narration — generating silence")
        _generate_silence(output_path, duration=2.0)
        return output_path, None

    # Clean formatting tags and ensure natural pauses between cards
    clean_narration = _prepare_clean_narration(narration)

    if not clean_narration:
        logger.warning(f"Scene {scene_number} has empty clean narration — generating silence")
        _generate_silence(output_path, duration=2.0)
        return output_path, None

    # Zero-cost test mode: length-proportional silence, no alignment (callers already
    # handle alignment_data=None by estimating timings from duration).
    if settings.use_mock_apis:
        _generate_silence(output_path, duration=_mock_tts_duration(clean_narration, language))
        logger.info(f"[MOCK] scene {scene_number} silent narration (no timestamps) → {output_path}")
        return output_path, None

    voice = voice_id if (voice_id and voice_id != "auto" and voice_id != "default") else get_voice_for_language(language)
    logger.info(f"Generating TTS with timestamps for scene {scene_number} (voice={voice[:8]}...): '{clean_narration[:50]}...'")

    alignment_data = None
    try:
        def _call_tts_with_timestamps():
            import base64
            from elevenlabs.client import ElevenLabs
            client_sync = ElevenLabs(api_key=settings.elevenlabs_api_key)
            
            response = client_sync.text_to_speech.convert_with_timestamps(
                voice_id=voice,
                text=clean_narration,
                model_id=settings.tts_model,
                output_format="mp3_44100_128",
            )
            
            # The SDK returns a pydantic model/object or a dict
            audio_b64 = getattr(response, "audio_base64", None)
            if audio_b64 is None and isinstance(response, dict):
                audio_b64 = response.get("audio_base64")
                
            audio_bytes = base64.b64decode(audio_b64) if audio_b64 else b""
            
            # Extract alignment info
            align_obj = getattr(response, "alignment", None)
            if align_obj is None and isinstance(response, dict):
                align_obj = response.get("alignment")
                
            alignment_dict = None
            if align_obj:
                # Retrieve characters, starts, ends
                chars = getattr(align_obj, "characters", None)
                if chars is None and isinstance(align_obj, dict):
                    chars = align_obj.get("characters")
                    
                starts = getattr(align_obj, "character_start_times_seconds", None)
                if starts is None and isinstance(align_obj, dict):
                    starts = align_obj.get("character_start_times_seconds")
                    
                ends = getattr(align_obj, "character_end_times_seconds", None)
                if ends is None and isinstance(align_obj, dict):
                    ends = align_obj.get("character_end_times_seconds")
                    
                if chars is not None and starts is not None and ends is not None:
                    alignment_dict = {
                        "characters": list(chars),
                        "character_start_times_seconds": list(starts),
                        "character_end_times_seconds": list(ends)
                    }
                    
            return audio_bytes, alignment_dict

        audio_bytes, alignment_data = await asyncio.to_thread(_call_tts_with_timestamps)

        if not audio_bytes:
            raise ValueError("ElevenLabs returned empty audio data")

        output_path.write_bytes(audio_bytes)
        logger.info(f"Saved scene {scene_number} audio with timestamps → {output_path} ({len(audio_bytes):,} bytes)")

    except Exception as e:
        logger.error(f"TTS with timestamps failed for scene {scene_number}: {e}")
        logger.info("Falling back to standard convert")
        # Try standard convert as fallback without timestamps
        try:
            await generate_scene_audio(
                narration=clean_narration,
                scene_number=scene_number,
                output_path=output_path,
                voice_id=voice_id,
                language=language,
            )
        except Exception as fallback_err:
            logger.error(f"Standard fallback also failed: {fallback_err}")
            _generate_silence(output_path, duration=3.0)

    return output_path, alignment_data


def _mock_tts_duration(text: str, language: str = "ko") -> float:
    """Estimate a natural narration duration from text length (USE_MOCK_APIS only).

    Uses the SAME natural speaking rates the script generator targets so a mocked
    run's total length tracks a real run's: ElevenLabs is ~5.6 Korean chars/sec and
    ~2.2 English words/sec (see script_generator). No artificial per-scene cap — the
    real API has none, so capping here would distort the whole-video duration (which
    is exactly what made an early mock run land at 89s instead of ~60s). A small
    floor avoids zero-length silence for empty/near-empty cards. voice_speed_factor
    is applied LATER by the pipeline (change_audio_speed), so we return the raw,
    unsped narration duration here — do not pre-divide by speed.
    """
    clean = (text or "").strip()
    if not clean:
        return 1.0
    if str(language).lower().startswith("en"):
        words = max(1, len(clean.split()))
        seconds = words / 2.2
    else:
        seconds = len(clean) / 5.6
    return max(1.0, seconds)


def _generate_silence(output_path: Path, duration: float = 2.0) -> None:
    """Generate a silent MP3 file as a fallback."""
    import struct
    import io

    # Minimal MP3 silence — use raw bytes for a valid MP3 frame
    # For a more robust approach, we'd use FFmpeg, but for fallback this works:
    # We'll create a tiny WAV-like silent file that mutagen can read
    sample_rate = 44100
    num_samples = int(sample_rate * duration)
    
    # Create WAV data (PCM silence)
    wav_data = io.BytesIO()
    # WAV header
    data_size = num_samples * 2  # 16-bit mono
    wav_data.write(b"RIFF")
    wav_data.write(struct.pack("<I", 36 + data_size))
    wav_data.write(b"WAVE")
    wav_data.write(b"fmt ")
    wav_data.write(struct.pack("<I", 16))       # chunk size
    wav_data.write(struct.pack("<H", 1))        # PCM format
    wav_data.write(struct.pack("<H", 1))        # mono
    wav_data.write(struct.pack("<I", sample_rate))
    wav_data.write(struct.pack("<I", sample_rate * 2))  # byte rate
    wav_data.write(struct.pack("<H", 2))        # block align
    wav_data.write(struct.pack("<H", 16))       # bits per sample
    wav_data.write(b"data")
    wav_data.write(struct.pack("<I", data_size))
    wav_data.write(b"\x00" * data_size)

    # Save as WAV (FFmpeg can handle WAV input)
    wav_path = output_path.with_suffix(".wav")
    wav_path.write_bytes(wav_data.getvalue())
    
    # If possible, convert to MP3 via ffmpeg for consistency
    try:
        import subprocess
        from app.utils.ffmpeg_helpers import get_ffmpeg_path
        ffmpeg = get_ffmpeg_path()
        subprocess.run(
            [ffmpeg, "-y", "-i", str(wav_path),
             "-codec:a", "libmp3lame", "-b:a", "128k",
             str(output_path)],
            capture_output=True, check=True,
        )
        wav_path.unlink(missing_ok=True)
    except Exception:
        # Fall back to WAV — FFmpeg can accept WAV as audio input too
        import shutil
        if wav_path.exists():
            shutil.move(str(wav_path), str(output_path))


def get_audio_duration(audio_path: Path) -> float:
    """
    Get duration of an audio file in seconds.
    Supports MP3 (via mutagen) and WAV (via wave module).
    Falls back to FFprobe if needed.
    """
    suffix = audio_path.suffix.lower()

    # Try mutagen for MP3
    if suffix == ".mp3":
        try:
            audio = MP3(str(audio_path))
            return audio.info.length
        except Exception as e:
            logger.warning(f"Mutagen MP3 parse failed: {e}")

    # Try wave module for WAV
    if suffix == ".wav":
        try:
            import wave
            with wave.open(str(audio_path), "rb") as wf:
                return wf.getnframes() / wf.getframerate()
        except Exception as e:
            logger.warning(f"Wave parse failed: {e}")

    # Fallback: use ffprobe
    try:
        import subprocess
        from app.utils.ffmpeg_helpers import get_ffprobe_path
        ffprobe = get_ffprobe_path()
        result = subprocess.run(
            [ffprobe, "-v", "quiet", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
            capture_output=True, text=True,
        )
        return float(result.stdout.strip())
    except Exception as e:
        logger.warning(f"FFprobe duration check failed: {e}")

    # Last resort — estimate from file size (128kbps MP3)
    file_size = audio_path.stat().st_size
    estimated = file_size / (128 * 1024 / 8)  # 128kbps
    logger.warning(f"Estimating duration from file size: {estimated:.2f}s")
    return max(estimated, 2.0)


async def generate_all_audio(
    scenes: list,
    job_dir: Path,
    language: str = "ko",
    voice_id: str = None,
    on_progress: callable = None,
) -> list[dict]:
    """
    Generate TTS audio for all scenes sequentially and measure durations.

    Args:
        scenes: List of ScriptScene objects
        job_dir: Job output directory
        language: Language code for voice selection
        voice_id: Optional specific voice ID to use
        on_progress: Optional callback(scene_number, total)

    Returns:
        List of dicts: [{path, duration, scene_number}, ...]
    """
    audio_dir = job_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    results = []

    # Sequential generation to preserve voice consistency
    for scene in scenes:
        audio_path = audio_dir / f"scene_{scene.scene_number:02d}.mp3"

        await generate_scene_audio(
            narration=scene.narration,
            scene_number=scene.scene_number,
            output_path=audio_path,
            voice_id=voice_id,
            language=language,
        )

        duration = get_audio_duration(audio_path)

        # Enforce minimum duration (avoid zero-length scenes)
        duration = max(duration, 1.5)

        results.append({
            "path": audio_path,
            "duration": duration,
            "scene_number": scene.scene_number,
        })

        if on_progress:
            await on_progress(scene.scene_number, len(scenes))

        logger.info(f"Scene {scene.scene_number} audio duration: {duration:.2f}s")

    total_duration = sum(r["duration"] for r in results)
    logger.info(f"Total narration duration: {total_duration:.2f}s across {len(results)} scenes")
    return results


async def generate_all_audio_with_timestamps(
    scenes: list,
    job_dir: Path,
    language: str = "ko",
    voice_id: str = None,
    on_progress: callable = None,
) -> list[dict]:
    """
    Generate TTS audio and alignment data for all parent scenes.

    Args:
        scenes: List of ScriptScene objects
        job_dir: Job output directory
        language: Language code for voice selection
        voice_id: Optional specific voice ID to use
        on_progress: Optional callback(scene_number, total)

    Returns:
        List of dicts: [{path, duration, scene_number, alignment}, ...]
    """
    audio_dir = job_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    results = []

    for scene in scenes:
        audio_path = audio_dir / f"scene_{scene.scene_number:02d}.mp3"

        _, alignment = await generate_scene_audio_with_timestamps(
            narration=scene.narration,
            scene_number=scene.scene_number,
            output_path=audio_path,
            voice_id=voice_id,
            language=language,
        )

        duration = get_audio_duration(audio_path)
        duration = max(duration, 1.5)

        results.append({
            "path": audio_path,
            "duration": duration,
            "scene_number": scene.scene_number,
            "alignment": alignment,
        })

        if on_progress:
            await on_progress(scene.scene_number, len(scenes))

        logger.info(f"Scene {scene.scene_number} audio duration: {duration:.2f}s")

    total_duration = sum(r["duration"] for r in results)
    logger.info(f"Total narration duration with timestamps: {total_duration:.2f}s across {len(results)} scenes")
    return results

