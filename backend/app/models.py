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
    duration_seconds: int = Field(default=60, ge=20, description="Target video duration in seconds (no upper cap; scales to user story length)")
    bgm_name: Optional[str] = Field(default="moonlight", description="BGM choice, or 'none'")
    use_crossfade: bool = Field(default=True, description="Whether to use crossfade transitions")
    crossfade_duration: float = Field(default=0.6, description="Crossfade transition duration in seconds")
    visual_style: Optional[str] = Field(default="pixar", description="Visual style selection")
    voice_speed_factor: float = Field(default=1.0, ge=0.5, le=2.0, description="Voice speed multiplier")
    bypass_validation: bool = Field(default=False, description="Bypass original work validation check")
    story: Optional[str] = Field(default=None, description="Custom manual story script to use directly")
    story_profile: Optional[str] = Field(default=None, description="Optional Story Profile ruleset override")
    manual_verbatim: bool = Field(default=False, description="Use the manual story text verbatim (only split into cards; no AI rewrite/hook/lesson)")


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

    # ── Final-safety-net metadata (F4-pre) ────────────────────────
    # A real LLM-generated script leaves these at their defaults. They are set
    # ONLY when generate_script falls back to a local mock script because every
    # provider candidate was exhausted. n8n / downstream MUST treat is_mock=True
    # as a degraded safety-net result, not a normal success.
    is_mock: bool = Field(default=False, description="True only when this script came from the mock safety net (all providers exhausted)")
    mock_reason: Optional[str] = Field(default=None, description="Terminal ErrorClass that triggered the mock (e.g. 'MODEL_NOT_FOUND', 'RATE_LIMITED', 'TRANSIENT')")
    provider_chain: list[str] = Field(default_factory=list, description="Ordered provider:model candidates that were attempted for this call")
    exhausted_providers: list[str] = Field(default_factory=list, description="provider:model candidates that failed/were blocked before the mock fired")


# ── Story Structure ───────────────────────────────────────────
# LLM-extracted, machine-consumable description of any source story.
# This is the data-driven replacement for the hardcoded Happy Prince
# event/asset tables. The story engine (planner, blueprint, continuity,
# vision QA) reads this instead of per-story Python. Knowledge lives in
# data (filled by the LLM); rules stay in code (generic invariants).
class StoryAsset(BaseModel):
    """A trackable object that can move between holders or disappear."""
    id: str = Field(..., description="Stable snake_case identifier, e.g. 'rickshaw', 'seolleongtang'")
    display_name: str = Field(..., description="Human/vision-facing label, e.g. 'wooden rickshaw'")
    initial_holder: str = Field(default="scene", description="Who/what holds the asset at story start (character id or 'scene')")
    transferable: bool = Field(default=True, description="Whether the asset can change holders during the story")
    symbol_tags: list[str] = Field(default_factory=list, description="Thematic/symbolic meanings this asset carries")


class StoryCharacter(BaseModel):
    """A character whose lifecycle/role the engine should track."""
    id: str = Field(..., description="Stable snake_case identifier, e.g. 'kim_cheom_ji'")
    display_name: str = Field(..., description="Human/vision-facing label")
    role: str = Field(default="supporting", description="'protagonist' | 'supporting' | 'antagonist'")
    can_die: bool = Field(default=False, description="Whether this character can die (enables no-revival invariant)")


class StoryEvent(BaseModel):
    """One causally-placed story beat. Mirrors story_planner_engine._event()."""
    id: str = Field(..., description="Stable snake_case identifier, e.g. 'wife_dies'")
    category: str = Field(default="required", description="'required' | 'consequence' | 'optional'")
    act: str = Field(..., description="'beginning' | 'middle' | 'ending'")
    purpose: str = Field(..., description="What this event accomplishes in the story")
    emotion: str = Field(..., description="Dominant emotion of the beat")
    dependencies: list[str] = Field(default_factory=list, description="Event ids that must occur before this one")
    consequences: list[str] = Field(default_factory=list, description="Event ids caused by this one")
    asset_transfers: list[dict] = Field(default_factory=list, description="[{asset_id, to}] state changes this event produces")
    theme_tags: list[str] = Field(default_factory=list, description="Theme ids advanced by this event")
    symbol_tags: list[str] = Field(default_factory=list, description="Symbol ids activated by this event")
    required_characters: list[str] = Field(default_factory=list, description="Character ids that must be present")
    required_objects: list[str] = Field(default_factory=list, description="Asset ids that must be present")
    optional: bool = Field(default=False, description="Whether this event may be compressed out under tight durations")


class StoryStructure(BaseModel):
    """Machine-readable plan of a source story, extracted by the LLM from the essence."""
    ruleset: str = Field(default="generic", description="Story profile ruleset; 'generic' for structure-driven stories")
    topic: Optional[str] = Field(default=None, description="Originating topic string")
    central_question: str = Field(default="What change gives this story its meaning?", description="The story's driving dramatic question")
    theme_statement: str = Field(default="Preserve the core transformation, consequence, and emotional resolution.", description="One-sentence thematic thesis")
    emotional_line: dict = Field(default_factory=dict, description="Emotion per stage: opening/rising/crisis/climax/resolution")
    key_terms: list[str] = Field(default_factory=list, description="Original proper nouns / places / pivotal events the narration MUST use verbatim (e.g. 인당수, 공양미 삼백석, 연꽃 환생) — not generic paraphrases")
    assets: list[StoryAsset] = Field(default_factory=list)
    characters: list[StoryCharacter] = Field(default_factory=list)
    events: list[StoryEvent] = Field(default_factory=list)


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
