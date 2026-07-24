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
    # Cost-driven choice (2026-07): gpt-image-1-mini keeps per-video image cost low.
    # Trade-off: mini renders painterly (watercolor/storybook) styles flatter and
    # de-textured than the full gpt-image-2. Switch back to "gpt-image-2" only if
    # painterly fidelity becomes the priority (cost jumps ~2.5x: $0.016 → $0.041/img).
    image_model: str = "gpt-image-1-mini"
    # gpt-image-1-mini quality tier: "low" | "medium" | "high". Trades cost for fidelity.
    # mini medium (1024x1536) ≈ $0.016/image vs low ≈ $0.004. Override via IMAGE_QUALITY env.
    image_quality: str = "medium"
    # ── Image post-processing (upscale + gentle sharpen) ──────────
    # Runs after each image is generated, before the video encode. Supersamples
    # the medium-tier render (upscale above the 1080x1920 video target, so ffmpeg
    # downscales) + a mild unsharp mask → crisper final video without paying for a
    # higher quality tier. Kept gentle; soft painterly styles (watercolor/storybook)
    # get an even lighter touch so their look is preserved. Toggle via IMAGE_POSTPROCESS.
    image_postprocess: bool = True
    image_postprocess_scale: float = 2.0
    # turbo_v2_5 costs the same as flash_v2_5 (both 0.5 credits/char) but produces
    # noticeably more natural narration — a same-cost quality upgrade. multilingual_v2
    # is higher quality still but ~2x the credits. Override via TTS_MODEL env.
    tts_model: str = "eleven_turbo_v2_5"

    # ── Image-to-Video (Seedance 2.0 via fal.ai) ──────────────
    # Powers the shortform SEMI-AUTO (manual) mode: selected scene images are
    # animated into short video clips. Without a key the animator falls back to a
    # local mock clip so the flow is testable at zero cost.
    # fal.ai reads the standard FAL_KEY env var; field name matches so
    # pydantic-settings maps FAL_KEY → fal_key automatically.
    fal_key: str = ""
    seedance_model: str = "bytedance/seedance-2.0/image-to-video"
    seedance_resolution: str = "720p"  # 480p | 720p | 1080p
    i2v_clip_seconds: int = 5  # default per-scene animation length (Seedance 4-15s)

    # ── Subtitle ──────────────────────────────────────────────
    # Translucency of the caption box, as an ASS alpha byte (00=opaque .. FF=clear).
    # Applied inline via \4a because libass ignores the Style BackColour alpha for
    # BorderStyle=3. "&H60" ≈ 62% opaque — background shows through slightly,
    # matching now.mp4's translucent bar.
    subtitle_box_alpha: str = "&H60"
    # Vertical position of the caption as a fraction of frame height (0=top,
    # 1=bottom). 0.50 = exact vertical centre, matching now.mp4.
    subtitle_y_ratio: float = 0.50

    # ── Output ────────────────────────────────────────────────
    output_dir: str = "./outputs"
    project_mission: str = "우리가 만드는 쇼츠는 교훈을 주기 위한 쇼츠임을 항상 기억한다."

    # ── Video Defaults (SHORTFORM — do not change; the shortform pipeline
    #    depends on these exact portrait values) ────────────────────────
    video_width: int = 1080
    video_height: int = 1920
    video_fps: int = 30

    # ── Longform Defaults (horizontal 16:9) ───────────────────────────
    # A SEPARATE longform pipeline reads these instead of the shortform
    # portrait values above. They are passed explicitly into the media
    # stages so the shortform path is never affected.
    longform_video_width: int = 1920
    longform_video_height: int = 1080
    # Landscape image size supported by gpt-image-1 (widescreen 3:2).
    longform_image_size: str = "1536x1024"
    # Wider frame fits far more text per caption line than the 1080-wide
    # portrait (which caps CJK cards at 9). Longform can use longer cards.
    longform_subtitle_max_cjk_chars: int = 22
    longform_subtitle_font_size: int = 64
    # Longform reuses a small pool of images across many narration scenes
    # instead of one image per scene, to keep image cost/time bounded.
    longform_images_per_story: int = 16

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

    # ── Testing / Cost control ────────────────────────────────
    # When true, ALL paid external calls (OpenAI text+image, ElevenLabs TTS) are
    # replaced by local deterministic mocks so the full pipeline can run end-to-end
    # at zero cost. The real story-structure / blueprint / QA logic still runs on
    # mock text, so gate behaviour is exercised; only the network calls are faked.
    # Enable with `USE_MOCK_APIS=1` in the environment (never leave on in prod).
    use_mock_apis: bool = False

    # ── Server ────────────────────────────────────────────────
    host: str = "0.0.0.0"
    port: int = 8000

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()

# Ensure output directory exists
Path(settings.output_dir).mkdir(parents=True, exist_ok=True)
