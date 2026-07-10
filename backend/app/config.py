"""
Application configuration — loads environment variables and provides
typed settings to all services.
"""
import os
from pathlib import Path
from pydantic_settings import BaseSettings
from dotenv import load_dotenv

load_dotenv(encoding="utf-8")


class Settings(BaseSettings):
    # ── API Keys ──────────────────────────────────────────────
    openai_api_key: str = ""
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "pNInz6obpgDQGcFmaJgB"
    elevenlabs_voice_ids: str = ""  # Comma-separated list of voice IDs

    # ── Model Config ──────────────────────────────────────────
    # Deprecated compatibility setting; new code should use thinking_model or formatting_model.
    llm_model: str = "gpt-4o"
    thinking_model: str = "gpt-4o"
    formatting_model: str = "gpt-4o-mini"
    # Cheap model for structured-extraction / JSON tasks during testing.
    # Override via STRUCTURE_MODEL env var; switch back to thinking_model for production quality.
    structure_model: str = "gpt-4o-mini"
    image_model: str = "gpt-image-1-mini"
    tts_model: str = "eleven_flash_v2_5"

    # ── Output ────────────────────────────────────────────────
    output_dir: str = "./outputs"
    project_mission: str = "우리가 만드는 쇼츠는 교훈을 주기 위한 쇼츠임을 항상 기억한다."

    # ── Video Defaults ────────────────────────────────────────
    video_width: int = 1080
    video_height: int = 1920
    video_fps: int = 30

    # ── Pacing and Speed ──────────────────────────────────────
    voice_speed_factor: float = 1.0
    pre_pause_seconds: float = 0.05
    post_pause_seconds_min: float = 0.15
    post_pause_seconds_max: float = 0.80

    # ── Transitions and Effects ──────────────────────────────
    use_crossfade: bool = True
    crossfade_duration: float = 0.6
    bgm_name: str = "moonlight"
    bgm_volume: float = 0.27

    # ── Server ────────────────────────────────────────────────
    host: str = "0.0.0.0"
    port: int = 8000

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()

# Ensure output directory exists
Path(settings.output_dir).mkdir(parents=True, exist_ok=True)
