"""
Pydantic models for request / response schemas and internal data structures.
"""
from __future__ import annotations
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


# ── Request ───────────────────────────────────────────────────
class GenerateRequest(BaseModel):
    """User-submitted video generation request."""
    topic: str = Field(..., min_length=1, max_length=200, description="Video topic / keyword")
    language: str = Field(default="ko", description="Language code: 'ko' or 'en'")
    duration_seconds: int = Field(default=60, ge=15, le=240, description="Target video duration in seconds")
    bgm_name: Optional[str] = Field(default="moonlight", description="BGM choice, or 'none'")
    use_crossfade: bool = Field(default=True, description="Whether to use crossfade transitions")
    crossfade_duration: float = Field(default=0.6, description="Crossfade transition duration in seconds")
    visual_style: Optional[str] = Field(default="pixar", description="Visual style selection")
    voice_speed_factor: float = Field(default=1.0, ge=0.5, le=2.0, description="Voice speed multiplier")
    bypass_validation: bool = Field(default=False, description="Bypass original work validation check")
    story: Optional[str] = Field(default=None, description="Custom manual story script to use directly")


# ── Script ────────────────────────────────────────────────────
class ScriptScene(BaseModel):
    """One scene in the generated script."""
    scene_number: int
    narration: Optional[str] = Field(default="", description="Narration text")
    image_prompt: str
    duration_hint: float = Field(default=7.0, description="Suggested duration in seconds")
    visual_tone: Optional[str] = Field(default="neutral", description="Visual tone: 'emotional', 'important', or 'neutral'")


class ImageSceneInput(BaseModel):
    """Input structure for one image scene generation."""
    scene_number: int
    image_prompt: str


class ImagesGenerateRequest(BaseModel):
    """Request payload for standalone image generation."""
    job_id: Optional[str] = Field(default=None, description="Optional job ID")
    character_sheet: Optional[str] = Field(default=None, description="Optional character sheet for visual consistency")
    visual_style: Optional[str] = Field(default="pixar", description="Visual style selection")
    scenes: list[ImageSceneInput]


class Script(BaseModel):
    """Full generated script with scenes."""
    title: str
    character_sheet: Optional[str] = Field(default="", description="Description of the main character(s) for consistency across scene images")
    scenes: list[ScriptScene]


# ── Job Status ────────────────────────────────────────────────
class JobStep(str, Enum):
    QUEUED = "queued"
    SCRIPT = "script"
    IMAGES = "images"
    TTS = "tts"
    RENDER = "render"
    COMPLETED = "completed"
    FAILED = "failed"


class JobStatus(BaseModel):
    """Represents current state of a video generation job."""
    job_id: str
    status: JobStep = JobStep.QUEUED
    progress: float = Field(default=0.0, ge=0.0, le=100.0)
    current_step: str = "대기 중"
    message: str = ""
    result_url: Optional[str] = None
    error: Optional[str] = None


# ── SSE Event ─────────────────────────────────────────────────
class SSEEvent(BaseModel):
    """Server-Sent Event payload."""
    step: JobStep
    progress: float
    message: str
    result_url: Optional[str] = None
    error: Optional[str] = None
    data: Optional[dict] = None
