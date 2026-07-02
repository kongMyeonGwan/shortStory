"""Story Engine profile registry."""
from __future__ import annotations

from app.models import Script
from app.services.story_engine.base import StoryProfile
from app.services.story_engine.generic import build_profile as build_generic_profile
from app.services.story_engine.happy_prince import build_profile as build_happy_prince_profile

_PROFILES: tuple[StoryProfile, ...] = (
    build_happy_prince_profile(),
    build_generic_profile(),
)


def list_profiles() -> tuple[StoryProfile, ...]:
    return _PROFILES


def get_profile(ruleset: str | None) -> StoryProfile:
    normalized = (ruleset or "generic").lower()
    for profile in _PROFILES:
        if profile.ruleset == normalized or normalized in profile.aliases:
            return profile
    return _PROFILES[-1]


def detect_profile(topic: str, script: Script) -> StoryProfile:
    for profile in _PROFILES:
        if profile.detect(topic, script):
            return profile
    return _PROFILES[-1]
