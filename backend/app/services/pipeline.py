"""
Pipeline Orchestrator — Manages the full video generation workflow:
Script → Images → TTS → Video Render

Reports progress via callback for SSE streaming to the frontend.

Key features:
  • End-to-end automation from topic → final MP4
  • Per-step SSE progress events for real-time frontend updates
  • voice_id passthrough for custom voice selection
  • Robust error handling with step-level granularity
  • Job artifacts saved (script JSON, images, audio, scene clips, final video)
"""
from __future__ import annotations
import logging
import json
import uuid
from pathlib import Path
from typing import AsyncGenerator, Optional

from app.config import settings
from app.models import GenerateRequest, Script, JobStep, SSEEvent
from app.services.script_generator import generate_script, analyze_topic_essence, extract_story_structure, ai_client, load_spec_document
from app.services.callback_qa import build_callback_qa_report
from app.services.emotion_qa import build_emotion_qa_report
from app.services.symbol_visual_consistency_qa import build_symbol_visual_consistency_report
from app.services.image_generator import build_image_vision_qa_report, generate_scene_images
from app.services.character_consistency_qa import build_character_consistency_qa_report
from app.services.final_story_qa import build_final_story_qa_report
from app.services.meaning_qa import build_meaning_qa_report
from app.services.theme_drift_qa import build_theme_drift_qa_report
from app.services.state_drift_qa import build_state_drift_qa_report
from app.services.object_lifetime_qa import build_object_lifetime_qa_report
from app.services.scene_transition_qa import build_scene_transition_qa_report
from app.services.director_composition_qa import build_director_composition_qa_report
from app.services.visual_style_drift_qa import build_visual_style_drift_report
from app.services.scene_importance_engine import build_scene_importance_report
from app.services.shot_planner import build_shot_plan_report
from app.services.emotion_curve_engine import build_emotion_curve_report
from app.services.narrative_pacing_engine import build_narrative_pacing_report
from app.services.visual_memory_engine import build_visual_memory_report, build_visual_memory_timeline_artifact
from app.services.cinematic_score_engine import build_cinematic_score_report
from app.services.director_report import build_director_report
from app.services.duration_scaling_engine import build_story_blueprint, retarget_story_blueprint_to_scene_count
from app.services.story_planner_engine import build_story_plan
from app.services.story_engine.profiles import get_profile
from app.services.event_dependency_graph import build_event_dependency_graph, validate_event_dependency_graph
from app.services.story_density_qa import build_story_density_report
from app.services.scene_purpose_qa import build_scene_purpose_report
from app.services.director_memory_engine import build_director_memory_report
from app.services.scene_diversity_qa import build_scene_diversity_report
from app.services.visual_coverage_qa import build_visual_coverage_report
from app.services.auto_repair_engine import build_auto_repair_plan
from app.services.final_cinematic_score import build_final_cinematic_score_report
from app.services.duration_structure_qa import build_duration_structure_qa_report
from app.services.repetition_qa import build_repetition_qa_report
from app.services.image_story_alignment_qa import build_image_story_alignment_report
from app.services.tts_generator import generate_all_audio_with_timestamps
from app.services.video_composer import compose_video
from app.services.story_continuity import (
    build_scene_continuity_prompt_map,
    build_story_continuity_qa_report_async,
    build_story_state_ledger_artifact,
    build_story_state_timeline_artifact,
    build_theme_state_timeline_artifact,
    build_symbol_state_timeline_artifact,
    build_character_arc_timeline_artifact,
    build_callback_timeline_artifact,
    build_emotion_state_timeline_artifact,
    build_object_lifetime_timeline_artifact,
    build_scene_transition_timeline_artifact,
    build_director_composition_timeline_artifact,
    build_visual_style_timeline_artifact,
    build_story_state_trace,
)
from app.utils.ffmpeg_helpers import (
    SubtitleSpec,
    sanitize_subtitle_text,
    sanitize_subtitle_card_text,
    build_subtitle_qa_report,
    build_final_mp4_qa_report,
    SubtitleValidationError,
)

logger = logging.getLogger(__name__)

# In-memory job store (replace with Redis/DB for production)
jobs: dict[str, dict] = {}


def _script_payload_for_client(script: Script) -> dict:
    """Serialize a Script for the SSE client, stripping markdown markers from
    narration. '**' (and friends) are internal styling artifacts, never valid
    display text, so they must not reach the frontend preview."""
    payload = json.loads(script.model_dump_json())
    for scene in payload.get("scenes", []):
        narration = scene.get("narration")
        if isinstance(narration, str):
            scene["narration"] = narration.replace("**", "").replace("__", "").replace("`", "")
    return payload


def _write_json_report(job_dir: Path, filename: str, report: dict) -> Path:
    path = job_dir / filename
    report.update({f"{filename.rsplit('.', 1)[0]}_path": str(path)})
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _merge_scene_prompt_maps(*maps: dict[int, str] | dict[str, str] | None) -> dict[int, str]:
    merged: dict[int, list[str]] = {}
    for mapping in maps:
        if not mapping:
            continue
        for key, value in mapping.items():
            try:
                scene_number = int(key)
            except (TypeError, ValueError):
                continue
            if value:
                merged.setdefault(scene_number, []).append(str(value))
    return {scene: "\n".join(parts) for scene, parts in merged.items() if parts}


def _repair_reports(**reports: dict | None) -> dict[str, dict]:
    return {name: report for name, report in reports.items() if isinstance(report, dict)}


def _profile_capabilities(ruleset: str | None) -> dict[str, bool]:
    return dict(get_profile(ruleset).qa_capabilities or {})


def _qa_enabled(capabilities: dict[str, bool], key: str, default: bool = False) -> bool:
    return bool(capabilities.get(key, default))


def _skipped_qa_report(ruleset: str | None, qa_name: str) -> dict:
    return {
        "status": "PASS",
        "ruleset": ruleset,
        "skipped": True,
        "reason": f"{qa_name} is disabled for this story profile",
        "issues": [],
    }


def _write_profile_qa_report(job_dir: Path, job_id: str, filename: str, report: dict, job_status_key: str, job_path_key: str) -> Path:
    report_path = job_dir / filename
    report.update({f"{filename.rsplit('.', 1)[0]}_path": str(report_path)})
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    jobs[job_id][job_status_key] = report["status"]
    jobs[job_id][job_path_key] = str(report_path)
    return report_path


def _collect_available_reports(local_vars: dict) -> dict[str, dict]:
    reports: dict[str, dict] = {}
    for name, value in local_vars.items():
        if name.endswith("_report") and isinstance(value, dict):
            reports[name[:-7]] = value
    return reports


def _write_final_cinematic_score_report(
    job_dir: Path,
    job_id: str,
    local_vars: dict,
    script: Script | None = None,
    audio_results: list[dict] | None = None,
    subtitles: list | None = None,
    qa_capabilities: dict[str, bool] | None = None,
    ruleset: str | None = None,
) -> dict:
    report = build_final_cinematic_score_report(
        reports=_collect_available_reports(local_vars),
        script=script,
        audio_results=audio_results,
        subtitles=subtitles,
    )
    report_path = _write_json_report(job_dir, "final_cinematic_score_report.json", report)
    jobs[job_id]["final_cinematic_score_status"] = report["status"]
    jobs[job_id]["final_cinematic_score_report_path"] = str(report_path)
    # Happy Prince enforces the cinematic score floor; structure-driven stories treat
    # it as a soft quality signal so an unattended run still produces the MP4.
    if report["status"] != "PASS":
        if _qa_enabled(qa_capabilities or {}, "profile_specific_final_story"):
            raise RuntimeError(f"Final Cinematic Score failed: {report['issues']}")
        logger.warning("Final Cinematic Score below floor (soft, ruleset=%s): %s", ruleset, report["issues"])
    return report


def generate_metadata_from_script(script: Script) -> tuple[str, list[str]]:
    """
    Generate social media description and hashtags from script scenes.
    """
    narrations = []
    for s in script.scenes:
        if s.narration:
            clean = s.narration.replace("**", "").replace("\n\n", " ").strip()
            narrations.append(clean)
    full_narr = " ".join(narrations)
    
    description = f"{script.title}\n\n{full_narr[:200]}..."
    
    words = [w for w in script.title.split() if len(w) > 1]
    hashtags = ["#shorts", "#쇼츠", f"#{script.title.replace(' ', '')}"]
    for w in words:
        cleaned_w = "".join(c for c in w if c.isalnum())
        if cleaned_w and f"#{cleaned_w}" not in hashtags:
            hashtags.append(f"#{cleaned_w}")
            
    for s in ["#viral", "#recommend", "#trending"]:
        if len(hashtags) < 5:
            hashtags.append(s)
            
    return description, hashtags[:6]


def _visible_text(text: str) -> str:
    return text.replace("**", "").strip()


def _visible_len(text: str) -> int:
    return len(_visible_text(text))


def _sanitize_and_flatten_subtitle_phrases(phrases: list[str]) -> list[str]:
    """Convert any multiline/Markdown phrase output into clean one-line cards."""
    flattened: list[str] = []
    for phrase in phrases:
        raw = str(phrase or "")
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
        raw = raw.replace("\\N", "\n").replace("\\n", "\n")
        parts = raw.split("\n")
        for part in parts:
            clean = sanitize_subtitle_card_text(part)
            if clean:
                flattened.append(clean)
    return flattened


def _write_subtitle_qa_report(job_dir: Path, subtitles: list[SubtitleSpec], max_len: int) -> dict:
    report = build_subtitle_qa_report(subtitles, max_len=max_len)
    report_path = job_dir / "subtitle_qa_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if report["status"] != "PASS":
        raise SubtitleValidationError(report["issues"])
    return report


async def _write_story_continuity_artifacts(script: Script, topic: str, job_dir: Path, story_blueprint: dict | None = None, story_structure=None, continuity_ai_client=None, continuity_advisory: bool = False) -> tuple[dict, dict, dict[int, str], list[dict]]:
    # Default to the shared client; tests inject a mock so they never hit the real LLM.
    continuity_ai_client = continuity_ai_client if continuity_ai_client is not None else ai_client
    trace = build_story_state_trace(script, topic=topic, story_blueprint=story_blueprint, story_structure=story_structure)
    trace_path = job_dir / "story_state_trace.json"
    trace_path.write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")

    ledger_artifact = build_story_state_ledger_artifact(trace)
    ledger_path = job_dir / "story_state_ledger.json"
    ledger_path.write_text(json.dumps(ledger_artifact, ensure_ascii=False, indent=2), encoding="utf-8")

    timeline_artifact = build_story_state_timeline_artifact(trace)
    timeline_path = job_dir / "story_state_timeline.json"
    timeline_path.write_text(json.dumps(timeline_artifact, ensure_ascii=False, indent=2), encoding="utf-8")

    theme_timeline_path = job_dir / "theme_state_timeline.json"
    theme_timeline_path.write_text(json.dumps(build_theme_state_timeline_artifact(trace), ensure_ascii=False, indent=2), encoding="utf-8")
    symbol_timeline_path = job_dir / "symbol_state_timeline.json"
    symbol_timeline_path.write_text(json.dumps(build_symbol_state_timeline_artifact(trace), ensure_ascii=False, indent=2), encoding="utf-8")
    character_arc_timeline_path = job_dir / "character_arc_timeline.json"
    character_arc_timeline_path.write_text(json.dumps(build_character_arc_timeline_artifact(trace), ensure_ascii=False, indent=2), encoding="utf-8")
    callback_timeline_path = job_dir / "callback_timeline.json"
    callback_timeline_path.write_text(json.dumps(build_callback_timeline_artifact(trace), ensure_ascii=False, indent=2), encoding="utf-8")
    emotion_timeline_path = job_dir / "emotion_state_timeline.json"
    emotion_timeline_path.write_text(json.dumps(build_emotion_state_timeline_artifact(trace), ensure_ascii=False, indent=2), encoding="utf-8")
    object_lifetime_timeline_path = job_dir / "object_lifetime_timeline.json"
    object_lifetime_timeline_path.write_text(json.dumps(build_object_lifetime_timeline_artifact(trace), ensure_ascii=False, indent=2), encoding="utf-8")
    scene_transition_timeline = build_scene_transition_timeline_artifact(trace, script)
    scene_transition_timeline_path = job_dir / "scene_transition_timeline.json"
    scene_transition_timeline_path.write_text(json.dumps(scene_transition_timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    director_composition_timeline = build_director_composition_timeline_artifact(trace, script)
    director_composition_timeline_path = job_dir / "director_composition_timeline.json"
    director_composition_timeline_path.write_text(json.dumps(director_composition_timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    visual_style_timeline = build_visual_style_timeline_artifact(trace, script)
    visual_style_timeline_path = job_dir / "visual_style_timeline.json"
    visual_style_timeline_path.write_text(json.dumps(visual_style_timeline, ensure_ascii=False, indent=2), encoding="utf-8")

    # LLM-judged report: heuristics flag candidates, the judge discards false
    # positives (an apple that is eaten, a flashback) so a job only fails on a
    # genuine contradiction. Fails open on the judge — never on the story.
    report = await build_story_continuity_qa_report_async(script, trace, continuity_ai_client, job_id=job_dir.name)
    report_path = job_dir / "story_continuity_qa_report.json"
    report.update({
        "story_state_trace_path": str(trace_path),
        "story_state_ledger_path": str(ledger_path),
        "story_state_timeline_path": str(timeline_path),
        "theme_state_timeline_path": str(theme_timeline_path),
        "symbol_state_timeline_path": str(symbol_timeline_path),
        "character_arc_timeline_path": str(character_arc_timeline_path),
        "callback_timeline_path": str(callback_timeline_path),
        "emotion_state_timeline_path": str(emotion_timeline_path),
        "object_lifetime_timeline_path": str(object_lifetime_timeline_path),
        "scene_transition_timeline_path": str(scene_transition_timeline_path),
        "director_composition_timeline_path": str(director_composition_timeline_path),
        "visual_style_timeline_path": str(visual_style_timeline_path),
        "story_continuity_qa_report_path": str(report_path),
    })
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if report["status"] != "PASS":
        if continuity_advisory:
            # Manual stories are human-authored: the user already vetted the plot, so
            # a "contradiction" here is almost always an LLM false positive (e.g. a
            # dementia character's selective memory). Log it, but never fail the job —
            # failing wastes the paid script/structure generation that already ran.
            logger.warning("Story Continuity QA not PASS but advisory (manual story): %s", report["issues"])
        else:
            raise RuntimeError(f"Story Continuity QA failed: {report['issues']}")

    return trace, report, build_scene_continuity_prompt_map(trace), ledger_artifact["ledger"]


def _is_terminal_korean_word(word: str) -> bool:
    clean = _visible_text(word).rstrip(".,!?~\"'”")
    if not clean:
        return False
    terminal_endings = (
        "습니다", "했어요", "했죠", "했지요", "해요", "해죠", "됐어요", "되었어요",
        "였어요", "이었어요", "입니다", "였죠", "이었죠", "다", "요", "죠",
    )
    return any(clean.endswith(ending) for ending in terminal_endings)


def _is_dependent_korean_word(word: str) -> bool:
    clean = _visible_text(word).rstrip(".,!?~\"'”")
    dependent_endings = (
        "기로", "도록", "려고", "하려고", "위해", "위해서", "하며", "하고", "면서", "기에",
    )
    return any(clean.endswith(ending) for ending in dependent_endings)


def _is_semantic_korean_unit(phrase: str) -> bool:
    words = phrase.split()
    return bool(words) and any(_is_dependent_korean_word(word) for word in words)


def _get_subtitle_card_max_len(scene_number: int, is_cjk: bool) -> int:
    """Return subtitle card length policy tuned for real one-line ASS rendering at fs114."""
    if not is_cjk:
        return 22
    return 9 if scene_number == 1 else 9


def _render_safe_cjk_card_len() -> int:
    """Return conservative CJK character capacity for 1080x1920 Shorts at fs114."""
    return 7


def _split_render_safe_words(words: list[str], safe_len: int) -> list[str]:
    """Split words into render-safe cards while keeping particles attached to their words."""
    from app.utils.subtitle_text import visible_len

    cards: list[str] = []
    current: list[str] = []
    for word in words:
        candidate_words = current + [word]
        candidate = " ".join(candidate_words)
        if current and visible_len(candidate) > safe_len:
            cards.append(" ".join(current))
            current = [word]
        else:
            current = candidate_words
    if current:
        cards.append(" ".join(current))

    safe_cards: list[str] = []
    for card in cards:
        if visible_len(card) <= safe_len:
            safe_cards.append(card)
            continue
        if " " in card:
            safe_cards.extend(_split_render_safe_words(card.split(), safe_len))
            continue
        safe_cards.extend(card[i:i + safe_len] for i in range(0, len(card), safe_len))
    return [card for card in safe_cards if card]


def split_long_phrase(phrase: str, max_len: int = 18) -> list[str]:
    """
    Recursively split a phrase into semantic subtitle cards.
    Uses shared P1 Korean semantic boundary scoring and keeps particles attached to words.
    """
    from app.utils.subtitle_text import (
        find_best_semantic_wrap_split,
        find_dependent_unit_card_split,
        find_leading_topic_card_split,
        find_terminal_predicate_card_split,
        visible_len,
    )

    phrase = " ".join(phrase.replace("\n", " ").replace("\\N", " ").split()).strip()
    phrase = visible_len.__globals__["visible_text"](phrase)
    if not phrase:
        return []

    if visible_len(phrase) <= max_len:
        if _is_cjk(phrase) and " " in phrase and max_len <= 18:
            words = phrase.split()
            terminal_split_idx = find_terminal_predicate_card_split(words, max_len)
            if terminal_split_idx is not None:
                left = " ".join(words[:terminal_split_idx]).strip()
                right = " ".join(words[terminal_split_idx:]).strip()
                return [left, right]
        return [phrase]

    if _is_cjk(phrase) and " " in phrase:
        words = phrase.split()
        split_idx = (
            find_leading_topic_card_split(words, max_len)
            or find_dependent_unit_card_split(words, max_len)
            or find_terminal_predicate_card_split(words, max_len)
            or find_best_semantic_wrap_split(words, max_len)
        )
        if split_idx is not None:
            left = " ".join(words[:split_idx]).strip()
            right = " ".join(words[split_idx:]).strip()
            result: list[str] = []
            result.extend(split_long_phrase(left, max_len=max_len))
            result.extend(split_long_phrase(right, max_len=max_len))
            return result

    words = phrase.split()
    if len(words) > 1:
        cards: list[str] = []
        current: list[str] = []
        for word in words:
            candidate_words = current + [word]
            candidate = " ".join(candidate_words)
            if current and visible_len(candidate) > max_len:
                cards.append(" ".join(current))
                current = [word]
            else:
                current = candidate_words
        if current:
            cards.append(" ".join(current))
        return cards

    return [phrase]

def _is_cjk(t: str) -> bool:
    for char in t:
        if any([
            "\u4e00" <= char <= "\u9fff",
            "\uac00" <= char <= "\ud7a3",
            "\u3040" <= char <= "\u309f",
            "\u30a0" <= char <= "\u30ff",
        ]):
            return True
    return False


def _split_text_into_phrases(text: str, max_len: Optional[int] = None) -> list[str]:
    """Split a narration paragraph into phrase-level strings."""
    logger.info("[KOREAN_TRACE] _split_text_into_phrases input repr=%r ascii=%s max_len=%r", text, ascii(text), max_len)
    text = text.strip()
    if not text:
        return []

    is_cjk_flag = _is_cjk(text)

    phrases = []
    # If double newlines are present, split by double newlines (structured subtitle cards)
    if "\n\n" in text:
        phrases = [p.replace("\n", " ").strip() for p in text.split("\n\n") if p.strip()]
        
    # If single newlines are present, use them
    elif "\n" in text:
        phrases = [p.strip() for p in text.split("\n") if p.strip()]
        
    else:
        import re
        
        # Step 1: Split by sentence boundaries and commas
        raw_segs = re.split(r'([.,?!]+)', text)
        
        segments = []
        current = ""
        for part in raw_segs:
            if re.match(r'^[.,?!]+$', part):
                current += part
            else:
                if current:
                    segments.append(current.strip())
                current = part
        if current:
            segments.append(current.strip())
            
        segments = [s for s in segments if s]
        
        # Step 2: Keep CJK segments intact here and let split_long_phrase()
        # apply the shared semantic card split policy once with the scene limit.
        for seg in segments:
            if not is_cjk_flag:
                max_chars = 32
                words = seg.split()
                temp_phrase = ""
                for word in words:
                    test_phrase = (temp_phrase + " " + word) if temp_phrase else word
                    if len(test_phrase) <= max_chars:
                        temp_phrase = test_phrase
                    else:
                        if temp_phrase:
                            phrases.append(temp_phrase)
                        temp_phrase = word
                if temp_phrase:
                    phrases.append(temp_phrase)
                continue

            phrases.append(seg)
                    
    phrases = [p.strip() for p in phrases if p.strip()]
    if not phrases:
        phrases = [text]

    # Ensure no phrase exceeds the maximum visual width limit (18 characters for CJK, 24 for English)
    if max_len is not None:
        limit = max_len
    else:
        limit = 18 if is_cjk_flag else 24
        
    final_phrases = []
    for p in phrases:
        final_phrases.extend(split_long_phrase(p, max_len=limit))
        
    final_phrases = _sanitize_and_flatten_subtitle_phrases(final_phrases)
    logger.info("[KOREAN_TRACE] _split_text_into_phrases output repr=%r ascii=%s", final_phrases, ascii(final_phrases))
    return final_phrases



def _align_subtitles(
    text: str,
    phrases: list[str],
    alignment: dict | None,
    total_duration: float,
) -> list[dict]:
    """
    Align split phrases with ElevenLabs character-level timestamps.
    Falls back to proportional timing estimation if alignment is missing.
    """
    if not phrases:
        return []

    # Clean character length measurement function
    def _clean_len(p: str) -> int:
        cleaned = p.replace("\n", " ").replace("**", "")
        cleaned = " ".join(cleaned.split()).strip()
        return len(cleaned)
        
    # Fallback timing estimator
    def _estimate_fallback() -> list[dict]:
        total_chars = sum(_clean_len(p) for p in phrases)
        if total_chars == 0:
            return [{"text": p, "start": 0.0, "end": total_duration} for p in phrases]
        
        timings = []
        current_time = 0.0
        for p in phrases:
            p_len = _clean_len(p)
            p_dur = (p_len / total_chars) * total_duration
            timings.append({
                "text": p,
                "start": current_time,
                "end": current_time + p_dur
            })
            current_time += p_dur
        return timings

    if not alignment:
        return _estimate_fallback()
        
    chars = alignment.get("characters", [])
    start_times = alignment.get("character_start_times_seconds", [])
    end_times = alignment.get("character_end_times_seconds", [])
    
    if not chars or not start_times or not end_times:
        return _estimate_fallback()
        
    num_align_chars = len(chars)
    char_idx = 0
    timings = []
    
    for phrase in phrases:
        # Create cleaned text for ElevenLabs character matching
        phrase_clean = phrase.replace("\n", " ").replace("**", "")
        phrase_clean = " ".join(phrase_clean.split()).strip()
        if not phrase_clean:
            continue
            
        first_time = None
        last_time = None
        
        match_idx = 0
        phrase_len = len(phrase_clean)
        
        while char_idx < num_align_chars and match_idx < phrase_len:
            align_char = chars[char_idx]
            expected_char = phrase_clean[match_idx]
            
            if align_char.strip() == expected_char.strip():
                if first_time is None:
                    first_time = start_times[char_idx]
                last_time = end_times[char_idx]
                match_idx += 1
                char_idx += 1
            else:
                if not align_char.strip():
                    char_idx += 1
                elif not expected_char.strip():
                    match_idx += 1
                else:
                    char_idx += 1
                    
        if first_time is None:
            first_time = start_times[max(0, char_idx - 1)] if start_times else 0.0
        if last_time is None:
            last_time = end_times[max(0, char_idx - 1)] if end_times else 0.0
            
        # Ensure start time is within bounds and start <= end
        first_time = max(0.0, min(first_time, total_duration))
        last_time = max(first_time, min(last_time, total_duration))
        
        # Append the original styled phrase text
        timings.append({
            "text": phrase,
            "start": first_time,
            "end": last_time
        })
        
    # Safety & emotional post-processing: make subtitles linger and transition slowly
    min_dur = 1.5
    if len(timings) * min_dur > total_duration:
        min_dur = total_duration / len(timings) if timings else 1.0

    if len(timings) == 1:
        # If there is only 1 card, make it cover the entire scene for maximum readability
        timings[0]["start"] = 0.0
        timings[0]["end"] = total_duration
    else:
        # Pass 1: Ensure each card has at least min_dur
        for i in range(len(timings)):
            t = timings[i]
            if t["end"] - t["start"] < min_dur:
                t["end"] = t["start"] + min_dur
                if t["end"] > total_duration:
                    t["end"] = total_duration
                    t["start"] = max(0.0, t["end"] - min_dur)

        # Pass 2: Resolve overlaps
        for i in range(1, len(timings)):
            if timings[i]["start"] < timings[i - 1]["end"]:
                timings[i]["start"] = timings[i - 1]["end"]
                timings[i]["end"] = max(timings[i]["start"] + min_dur, timings[i]["end"])
                if timings[i]["end"] > total_duration:
                    timings[i]["end"] = total_duration

        # Pass 3: Fill remaining gaps to keep cards on-screen longer (slowing down replacement speed)
        for i in range(len(timings) - 1):
            if timings[i]["end"] < timings[i + 1]["start"]:
                timings[i]["end"] = timings[i + 1]["start"]
                
        if timings and timings[-1]["end"] < total_duration:
            timings[-1]["end"] = total_duration

    return timings


async def run_pipeline(
    request: GenerateRequest,
    voice_id: Optional[str] = None,
    job_id: Optional[str] = None,
) -> AsyncGenerator[SSEEvent, None]:
    """
    Execute the full video generation pipeline, yielding SSE events
    for real-time progress updates.
    """
    if job_id is None:
        job_id = str(uuid.uuid4())[:8]
    job_dir = Path(settings.output_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    if job_id not in jobs:
        jobs[job_id] = {}
    jobs[job_id].update({"status": JobStep.QUEUED, "job_dir": str(job_dir), "job_id": job_id})

    try:
        # ══════════════════════════════════════════════════════════
        # Step 1: Script Generation
        # ══════════════════════════════════════════════════════════
        if request.story:
            yield SSEEvent(
                step=JobStep.SCRIPT,
                progress=2.0,
                message="📝 입력하신 수동 스토리를 읽고 있습니다...",
            )
            essence_md = "Manual Story Mode: Pre-validation bypassed."
            essence_path = job_dir / "essence_analysis.md"
            essence_path.write_text(essence_md, encoding="utf-8")

            yield SSEEvent(
                step=JobStep.SCRIPT,
                progress=5.0,
                message="🤖 AI가 입력된 스토리를 기반으로 숏폼 대본을 재구성하고 있습니다...",
            )
        else:
            yield SSEEvent(
                step=JobStep.SCRIPT,
                progress=2.0,
                message="🔍 주제의 본질적인 사실과 의도를 분석하고 있습니다...",
            )

            essence_md = await analyze_topic_essence(
                topic=request.topic,
                language=request.language,
                bypass_validation=request.bypass_validation,
            )

            # Save essence analysis markdown file for reference
            essence_path = job_dir / "essence_analysis.md"
            essence_path.write_text(essence_md, encoding="utf-8")

            yield SSEEvent(
                step=JobStep.SCRIPT,
                progress=5.0,
                message="🤖 AI가 분석된 본질을 바탕으로 대본을 작성하고 있습니다...",
            )

        from app.services.style_registry import VISUAL_STYLES
        style_prefix = None
        if request.visual_style and request.visual_style.lower() in VISUAL_STYLES:
            style_prefix = VISUAL_STYLES[request.visual_style.lower()]["prefix"]

        # Extract a machine-readable story structure (data-driven story engine).
        # Happy Prince keeps its hardcoded tables; every other topic is driven by this.
        story_structure = await extract_story_structure(
            essence=essence_md if not request.story else (request.story or ""),
            topic=request.topic,
            requested_ruleset=request.story_profile,
        )
        story_structure_path = job_dir / "story_structure.json"
        story_structure_path.write_text(story_structure.model_dump_json(indent=2), encoding="utf-8")
        jobs[job_id]["story_structure_path"] = str(story_structure_path)

        story_plan = build_story_plan(
            duration_seconds=request.duration_seconds,
            topic=request.topic,
            essence=essence_md if not request.story else None,
            manual_story=request.story,
            requested_ruleset=request.story_profile,
            story_structure=story_structure,
        )
        story_plan_path = _write_json_report(job_dir, "story_plan.json", story_plan)
        jobs[job_id]["story_plan_path"] = str(story_plan_path)

        event_dependency_graph = build_event_dependency_graph(story_plan)
        event_dependency_graph_path = _write_json_report(job_dir, "event_dependency_graph.json", event_dependency_graph)
        jobs[job_id]["event_dependency_graph_path"] = str(event_dependency_graph_path)

        story_blueprint = build_story_blueprint(
            duration_seconds=request.duration_seconds,
            topic=request.topic,
            essence=essence_md if not request.story else request.story,
            story_plan=story_plan,
            story_structure=story_structure,
            voice_speed_factor=request.voice_speed_factor,
        )
        story_blueprint_path = job_dir / "story_blueprint.json"
        story_blueprint_path.write_text(json.dumps(story_blueprint, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["story_blueprint_path"] = str(story_blueprint_path)

        blueprint_dependency_report = validate_event_dependency_graph(event_dependency_graph, story_blueprint=story_blueprint)
        blueprint_dependency_report_path = _write_json_report(job_dir, "blueprint_dependency_report.json", blueprint_dependency_report)
        jobs[job_id]["blueprint_dependency_report_path"] = str(blueprint_dependency_report_path)
        jobs[job_id]["blueprint_dependency_status"] = blueprint_dependency_report["status"]
        if blueprint_dependency_report["status"] != "PASS":
            raise RuntimeError(f"Blueprint Dependency Graph failed: {blueprint_dependency_report['issues']}")

        script = await generate_script(
            topic=request.topic,
            language=request.language,
            duration_seconds=request.duration_seconds,
            essence=essence_md if not request.story else None,
            style_prefix=style_prefix,
            voice_speed_factor=request.voice_speed_factor,
            manual_story=request.story,
            manual_verbatim=getattr(request, "manual_verbatim", False),
            story_blueprint=story_blueprint,
            spec_document=load_spec_document("SHORT.md"),
        )

        # Verbatim manual mode splits the user's own text, so the resulting scene
        # count follows the story's natural length rather than the duration-derived
        # blueprint. Retarget the blueprint to the actual scene count (same tool the
        # JSON-import path uses) so blueprint-coupled QA (duration structure, density,
        # scene purpose, ...) validate against a matching plan instead of failing on a
        # scene-count mismatch.
        if getattr(request, "manual_verbatim", False) and request.story:
            story_blueprint = retarget_story_blueprint_to_scene_count(
                story_blueprint, len(script.scenes), request.duration_seconds
            )
            story_blueprint_path.write_text(json.dumps(story_blueprint, ensure_ascii=False, indent=2), encoding="utf-8")

        # Save script JSON for reference
        script_path = job_dir / "script.json"
        script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")

        story_state_trace, story_continuity_qa_report, scene_continuity_prompts, scene_state_ledger = await _write_story_continuity_artifacts(
            script=script,
            topic=request.topic,
            job_dir=job_dir,
            story_blueprint=story_blueprint,
            story_structure=story_structure,
            continuity_advisory=bool(getattr(request, "story", None)),
        )
        jobs[job_id]["story_continuity_qa_status"] = story_continuity_qa_report["status"]
        jobs[job_id]["story_continuity_qa_report_path"] = story_continuity_qa_report["story_continuity_qa_report_path"]
        jobs[job_id]["story_state_trace_path"] = story_continuity_qa_report["story_state_trace_path"]
        jobs[job_id]["story_state_ledger_path"] = story_continuity_qa_report["story_state_ledger_path"]
        jobs[job_id]["story_state_timeline_path"] = story_continuity_qa_report["story_state_timeline_path"]
        selected_ruleset = story_state_trace.get("ruleset") or story_blueprint.get("ruleset") or story_plan.get("ruleset")
        qa_capabilities = _profile_capabilities(selected_ruleset)
        jobs[job_id]["story_profile"] = selected_ruleset
        jobs[job_id]["qa_capabilities"] = qa_capabilities

        event_dependency_report = validate_event_dependency_graph(event_dependency_graph, story_blueprint=story_blueprint, story_state_trace=story_state_trace)
        event_dependency_report_path = _write_json_report(job_dir, "event_dependency_report.json", event_dependency_report)
        jobs[job_id]["event_dependency_status"] = event_dependency_report["status"]
        jobs[job_id]["event_dependency_report_path"] = str(event_dependency_report_path)
        if event_dependency_report["status"] != "PASS":
            raise RuntimeError(f"Event Dependency Graph failed: {event_dependency_report['issues']}")

        # Verbatim manual mode: the scene count follows the user's own text, so
        # duration/scene-count/length-structure QAs (which police AI-planned pacing)
        # are downgraded to advisory. The user explicitly chose "use my story as-is",
        # so a short story yielding a short video is intended, not an error.
        _verbatim_mode = bool(getattr(request, "manual_verbatim", False) and getattr(request, "story", None))

        duration_structure_qa_report = build_duration_structure_qa_report(story_blueprint, script, story_state_trace)
        duration_structure_qa_report_path = job_dir / "duration_structure_qa_report.json"
        duration_structure_qa_report.update({"duration_structure_qa_report_path": str(duration_structure_qa_report_path)})
        duration_structure_qa_report_path.write_text(json.dumps(duration_structure_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["duration_structure_qa_status"] = duration_structure_qa_report["status"]
        jobs[job_id]["duration_structure_qa_report_path"] = str(duration_structure_qa_report_path)
        if duration_structure_qa_report["status"] != "PASS":
            if _verbatim_mode:
                logger.warning("Verbatim mode: Duration Structure QA not PASS but advisory: %s", duration_structure_qa_report["issues"])
            else:
                raise RuntimeError(f"Duration Structure QA failed: {duration_structure_qa_report['issues']}")

        story_density_report = build_story_density_report(story_plan, story_blueprint, script, story_state_trace)
        story_density_report_path = _write_json_report(job_dir, "story_density_report.json", story_density_report)
        jobs[job_id]["story_density_status"] = story_density_report["status"]
        jobs[job_id]["story_density_report_path"] = str(story_density_report_path)
        if story_density_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "story_density") and not _verbatim_mode:
            raise RuntimeError(f"Story Density QA failed: {story_density_report['issues']}")

        scene_purpose_report = build_scene_purpose_report(story_blueprint, script, story_state_trace)
        scene_purpose_report_path = _write_json_report(job_dir, "scene_purpose_report.json", scene_purpose_report)
        jobs[job_id]["scene_purpose_status"] = scene_purpose_report["status"]
        jobs[job_id]["scene_purpose_report_path"] = str(scene_purpose_report_path)
        if scene_purpose_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "scene_purpose") and not _verbatim_mode:
            raise RuntimeError(f"Scene Purpose QA failed: {scene_purpose_report['issues']}")

        repetition_qa_report = build_repetition_qa_report(script, story_blueprint)
        repetition_qa_report_path = job_dir / "repetition_qa_report.json"
        repetition_qa_report.update({"repetition_qa_report_path": str(repetition_qa_report_path)})
        repetition_qa_report_path.write_text(json.dumps(repetition_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["repetition_qa_status"] = repetition_qa_report["status"]
        jobs[job_id]["repetition_qa_report_path"] = str(repetition_qa_report_path)
        if repetition_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "repetition"):
            raise RuntimeError(f"Repetition QA failed: {repetition_qa_report['issues']}")

        yield SSEEvent(
            step=JobStep.SCRIPT,
            progress=15.0,
            message=f"✅ 대본 완성: '{script.title}' ({len(script.scenes)}개 장면)",
            data=_script_payload_for_client(script),
        )

        # ══════════════════════════════════════════════════════════
        # Step 2: Image Generation
        # ══════════════════════════════════════════════════════════
        num_scenes = len(script.scenes)
        yield SSEEvent(
            step=JobStep.IMAGES,
            progress=20.0,
            message=f"🎨 {num_scenes}개 장면 이미지를 생성합니다...",
        )

        async def on_image_progress(current: int, total: int):
            nonlocal num_scenes
            pct = 20.0 + (current / total) * 30.0  # 20% → 50%
            # We don't yield here directly, but caller can track or we could yield if we shared generator context.

        initial_director_memory_report = build_director_memory_report(story_blueprint, story_state_trace)
        initial_director_memory_report_path = _write_json_report(job_dir, "director_memory_initial_report.json", initial_director_memory_report)
        jobs[job_id]["director_memory_initial_report_path"] = str(initial_director_memory_report_path)
        image_prompt_constraints = _merge_scene_prompt_maps(scene_continuity_prompts, initial_director_memory_report.get("prompt_constraints_by_scene", {}))

        scene_states_by_number = {}
        for row in scene_state_ledger:
            if not isinstance(row, dict) or row.get("scene_number") is None:
                continue
            scene_state = row.get("state", row)
            if isinstance(scene_state, dict):
                scene_state = dict(scene_state)
                scene_state["events"] = row.get("events", [])
            scene_states_by_number[int(row.get("scene_number"))] = scene_state

        image_paths = await generate_scene_images(
            scenes=script.scenes,
            job_dir=job_dir,
            character_sheet=script.character_sheet,
            visual_style=request.visual_style,
            scene_continuity_prompts=image_prompt_constraints,
            scene_states_by_number=scene_states_by_number,
        )

        image_vision_qa_report = await build_image_vision_qa_report(
            scenes=script.scenes,
            image_paths=image_paths,
            scene_state_ledger=scene_state_ledger,
            ruleset=story_state_trace.get("ruleset"),
            visual_style=request.visual_style,
        )
        image_vision_qa_report_path = job_dir / "image_vision_qa_report.json"
        image_vision_qa_report.update({"image_vision_qa_report_path": str(image_vision_qa_report_path)})
        image_vision_qa_report_path.write_text(
            json.dumps(image_vision_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs[job_id]["image_vision_qa_status"] = image_vision_qa_report["status"]
        jobs[job_id]["image_vision_qa_report_path"] = str(image_vision_qa_report_path)
        # Happy Prince enforces vision QA strictly (proven asset fields). Structure-driven
        # stories treat vision asset drift as a soft warning so a single continuity miss
        # doesn't kill an unattended run; the report still records the FAIL for review.
        if image_vision_qa_report["status"] != "PASS":
            if _qa_enabled(qa_capabilities, "profile_specific_vision"):
                raise RuntimeError(f"Image Vision QA failed: {image_vision_qa_report['issues']}")
            logger.warning(
                "Image Vision QA reported issues (soft, ruleset=%s): %s",
                selected_ruleset, image_vision_qa_report["issues"],
            )

        image_story_alignment_report = build_image_story_alignment_report(script, story_blueprint, image_vision_qa_report, scene_state_ledger)
        image_story_alignment_report_path = job_dir / "image_story_alignment_report.json"
        image_story_alignment_report.update({"image_story_alignment_report_path": str(image_story_alignment_report_path)})
        image_story_alignment_report_path.write_text(json.dumps(image_story_alignment_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["image_story_alignment_status"] = image_story_alignment_report["status"]
        jobs[job_id]["image_story_alignment_report_path"] = str(image_story_alignment_report_path)
        if image_story_alignment_report["status"] != "PASS":
            raise RuntimeError(f"Image-Story Alignment QA failed: {image_story_alignment_report['issues']}")

        state_drift_qa_report = build_state_drift_qa_report(
            scene_state_ledger=scene_state_ledger,
            image_vision_qa_report=image_vision_qa_report,
            story_continuity_qa_report=story_continuity_qa_report,
        )
        state_drift_qa_report_path = job_dir / "state_drift_qa_report.json"
        state_drift_qa_report.update({"state_drift_qa_report_path": str(state_drift_qa_report_path)})
        state_drift_qa_report_path.write_text(
            json.dumps(state_drift_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs[job_id]["state_drift_qa_status"] = state_drift_qa_report["status"]
        jobs[job_id]["state_drift_qa_report_path"] = str(state_drift_qa_report_path)
        if state_drift_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "state_drift"):
            raise RuntimeError(f"State Drift QA failed: {state_drift_qa_report['issues']}")

        object_lifetime_qa_report = build_object_lifetime_qa_report(scene_state_ledger, image_vision_qa_report)
        object_lifetime_qa_report_path = job_dir / "object_lifetime_qa_report.json"
        object_lifetime_qa_report.update({"object_lifetime_qa_report_path": str(object_lifetime_qa_report_path)})
        object_lifetime_qa_report_path.write_text(json.dumps(object_lifetime_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["object_lifetime_qa_status"] = object_lifetime_qa_report["status"]
        jobs[job_id]["object_lifetime_qa_report_path"] = str(object_lifetime_qa_report_path)
        if object_lifetime_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "object_lifetime"):
            raise RuntimeError(f"Object Lifetime QA failed: {object_lifetime_qa_report['issues']}")

        scene_transition_timeline = build_scene_transition_timeline_artifact(story_state_trace, script)
        scene_transition_qa_report = build_scene_transition_qa_report(scene_transition_timeline, image_vision_qa_report)
        scene_transition_qa_report_path = job_dir / "scene_transition_qa_report.json"
        scene_transition_qa_report.update({"scene_transition_qa_report_path": str(scene_transition_qa_report_path)})
        scene_transition_qa_report_path.write_text(json.dumps(scene_transition_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["scene_transition_qa_status"] = scene_transition_qa_report["status"]
        jobs[job_id]["scene_transition_qa_report_path"] = str(scene_transition_qa_report_path)
        if scene_transition_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "scene_transition"):
            raise RuntimeError(f"Scene Transition QA failed: {scene_transition_qa_report['issues']}")

        theme_drift_qa_report = build_theme_drift_qa_report(script, scene_state_ledger)
        theme_drift_qa_report_path = job_dir / "theme_drift_qa_report.json"
        theme_drift_qa_report.update({"theme_drift_qa_report_path": str(theme_drift_qa_report_path)})
        theme_drift_qa_report_path.write_text(json.dumps(theme_drift_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["theme_drift_qa_status"] = theme_drift_qa_report["status"]
        jobs[job_id]["theme_drift_qa_report_path"] = str(theme_drift_qa_report_path)
        if theme_drift_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "theme_drift"):
            raise RuntimeError(f"Theme Drift QA failed: {theme_drift_qa_report['issues']}")

        callback_qa_report = build_callback_qa_report(script, story_state_trace)
        callback_qa_report_path = job_dir / "callback_qa_report.json"
        callback_qa_report.update({"callback_qa_report_path": str(callback_qa_report_path)})
        callback_qa_report_path.write_text(json.dumps(callback_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["callback_qa_status"] = callback_qa_report["status"]
        jobs[job_id]["callback_qa_report_path"] = str(callback_qa_report_path)
        if callback_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "callback"):
            raise RuntimeError(f"Callback QA failed: {callback_qa_report['callback_issues']}")

        emotion_qa_report = build_emotion_qa_report(script, story_state_trace)
        emotion_qa_report_path = job_dir / "emotion_qa_report.json"
        emotion_qa_report.update({"emotion_qa_report_path": str(emotion_qa_report_path)})
        emotion_qa_report_path.write_text(json.dumps(emotion_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["emotion_qa_status"] = emotion_qa_report["status"]
        jobs[job_id]["emotion_qa_report_path"] = str(emotion_qa_report_path)
        if emotion_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "emotion"):
            raise RuntimeError(f"Emotion QA failed: {emotion_qa_report['emotion_issues']}")

        symbol_visual_consistency_report = build_symbol_visual_consistency_report(scene_state_ledger, image_vision_qa_report)
        symbol_visual_consistency_report_path = job_dir / "symbol_visual_consistency_report.json"
        symbol_visual_consistency_report.update({"symbol_visual_consistency_report_path": str(symbol_visual_consistency_report_path)})
        symbol_visual_consistency_report_path.write_text(json.dumps(symbol_visual_consistency_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["symbol_visual_consistency_status"] = symbol_visual_consistency_report["status"]
        jobs[job_id]["symbol_visual_consistency_report_path"] = str(symbol_visual_consistency_report_path)
        if symbol_visual_consistency_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "symbol_visual_consistency"):
            raise RuntimeError(f"Symbol Visual Consistency QA failed: {symbol_visual_consistency_report['issues']}")

        character_consistency_qa_report = await build_character_consistency_qa_report(
            script=script,
            image_paths=image_paths,
            topic=request.topic if 'request' in locals() else title,
        )
        character_consistency_qa_report_path = job_dir / "character_consistency_qa_report.json"
        character_consistency_qa_report.update({"character_consistency_qa_report_path": str(character_consistency_qa_report_path)})
        character_consistency_qa_report_path.write_text(
            json.dumps(character_consistency_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs[job_id]["character_consistency_qa_status"] = character_consistency_qa_report["status"]
        jobs[job_id]["character_consistency_qa_report_path"] = str(character_consistency_qa_report_path)
        if character_consistency_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "character_consistency"):
            raise RuntimeError(f"Character Consistency QA failed: {character_consistency_qa_report['issues']}")

        director_composition_timeline = build_director_composition_timeline_artifact(story_state_trace, script)
        director_composition_qa_report = build_director_composition_qa_report(director_composition_timeline, image_vision_qa_report)
        director_composition_qa_report_path = job_dir / "director_composition_qa_report.json"
        director_composition_qa_report.update({"director_composition_qa_report_path": str(director_composition_qa_report_path)})
        director_composition_qa_report_path.write_text(json.dumps(director_composition_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["director_composition_qa_status"] = director_composition_qa_report["status"]
        jobs[job_id]["director_composition_qa_report_path"] = str(director_composition_qa_report_path)
        if director_composition_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "director_composition"):
            raise RuntimeError(f"Director Composition QA failed: {director_composition_qa_report['issues']}")

        visual_style_timeline = build_visual_style_timeline_artifact(story_state_trace, script, request.visual_style if 'request' in locals() else None)
        visual_style_drift_report = build_visual_style_drift_report(image_vision_qa_report, visual_style_timeline, request.visual_style if 'request' in locals() else None)
        visual_style_drift_report_path = job_dir / "visual_style_drift_report.json"
        visual_style_drift_report.update({"visual_style_drift_report_path": str(visual_style_drift_report_path)})
        visual_style_drift_report_path.write_text(json.dumps(visual_style_drift_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["visual_style_drift_status"] = visual_style_drift_report["status"]
        jobs[job_id]["visual_style_drift_report_path"] = str(visual_style_drift_report_path)
        if visual_style_drift_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "visual_style_drift"):
            raise RuntimeError(f"Visual Style Drift QA failed: {visual_style_drift_report['issues']}")

        scene_importance_report = build_scene_importance_report(scene_state_ledger, story_blueprint)
        scene_importance_report_path = job_dir / "scene_importance_report.json"
        scene_importance_report.update({"scene_importance_report_path": str(scene_importance_report_path)})
        scene_importance_report_path.write_text(json.dumps(scene_importance_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["scene_importance_status"] = scene_importance_report["status"]
        jobs[job_id]["scene_importance_report_path"] = str(scene_importance_report_path)
        if scene_importance_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "scene_importance"):
            raise RuntimeError(f"Scene Importance Engine failed: {scene_importance_report['issues']}")

        shot_plan_report = build_shot_plan_report(scene_state_ledger, scene_importance_report, image_vision_qa_report)
        shot_plan_report_path = job_dir / "shot_plan_report.json"
        shot_plan_report.update({"shot_plan_report_path": str(shot_plan_report_path)})
        shot_plan_report_path.write_text(json.dumps(shot_plan_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["shot_plan_status"] = shot_plan_report["status"]
        jobs[job_id]["shot_plan_report_path"] = str(shot_plan_report_path)
        if shot_plan_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "shot_plan"):
            raise RuntimeError(f"Shot Planner failed: {shot_plan_report['issues']}")

        emotion_curve_report = build_emotion_curve_report(story_state_trace, emotion_qa_report, story_blueprint=story_blueprint)
        emotion_curve_report_path = job_dir / "emotion_curve_report.json"
        emotion_curve_report.update({"emotion_curve_report_path": str(emotion_curve_report_path)})
        emotion_curve_report_path.write_text(json.dumps(emotion_curve_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["emotion_curve_status"] = emotion_curve_report["status"]
        jobs[job_id]["emotion_curve_report_path"] = str(emotion_curve_report_path)
        if emotion_curve_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "emotion_curve"):
            raise RuntimeError(f"Emotion Curve Engine failed: {emotion_curve_report['issues']}")

        narrative_pacing_report = build_narrative_pacing_report(scene_state_ledger, scene_importance_report, shot_plan_report, story_blueprint)
        narrative_pacing_report_path = job_dir / "narrative_pacing_report.json"
        narrative_pacing_report.update({"narrative_pacing_report_path": str(narrative_pacing_report_path)})
        narrative_pacing_report_path.write_text(json.dumps(narrative_pacing_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["narrative_pacing_status"] = narrative_pacing_report["status"]
        jobs[job_id]["narrative_pacing_report_path"] = str(narrative_pacing_report_path)
        if narrative_pacing_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "narrative_pacing"):
            raise RuntimeError(f"Narrative Pacing Engine failed: {narrative_pacing_report['issues']}")

        visual_memory_report = build_visual_memory_report(image_vision_qa_report, character_consistency_qa_report, visual_style_drift_report)
        visual_memory_report_path = job_dir / "visual_memory_report.json"
        visual_memory_report.update({"visual_memory_report_path": str(visual_memory_report_path)})
        visual_memory_report_path.write_text(json.dumps(visual_memory_report, ensure_ascii=False, indent=2), encoding="utf-8")
        visual_memory_timeline_path = job_dir / "visual_memory_timeline.json"
        visual_memory_timeline_path.write_text(json.dumps(build_visual_memory_timeline_artifact(visual_memory_report), ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["visual_memory_status"] = visual_memory_report["status"]
        jobs[job_id]["visual_memory_report_path"] = str(visual_memory_report_path)
        jobs[job_id]["visual_memory_timeline_path"] = str(visual_memory_timeline_path)
        if visual_memory_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "visual_memory"):
            raise RuntimeError(f"Visual Memory Engine failed: {visual_memory_report['issues']}")

        director_memory_report = build_director_memory_report(
            story_blueprint=story_blueprint,
            story_state_trace=story_state_trace,
            image_vision_qa_report=image_vision_qa_report,
            visual_memory_report=visual_memory_report,
            director_composition_qa_report=director_composition_qa_report,
            shot_plan_report=shot_plan_report,
            visual_style_drift_report=visual_style_drift_report,
        )
        director_memory_report_path = _write_json_report(job_dir, "director_memory_report.json", director_memory_report)
        jobs[job_id]["director_memory_status"] = director_memory_report["status"]
        jobs[job_id]["director_memory_report_path"] = str(director_memory_report_path)
        if director_memory_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "director_memory"):
            raise RuntimeError(f"Director Memory Engine failed: {director_memory_report['issues']}")

        scene_diversity_report = build_scene_diversity_report(script, story_blueprint, image_vision_qa_report, shot_plan_report, emotion_qa_report)
        scene_diversity_report_path = _write_json_report(job_dir, "scene_diversity_report.json", scene_diversity_report)
        jobs[job_id]["scene_diversity_status"] = scene_diversity_report["status"]
        jobs[job_id]["scene_diversity_report_path"] = str(scene_diversity_report_path)
        scene_diversity_for_gate = scene_diversity_report
        if scene_diversity_report["status"] != "PASS":
            jobs[job_id].setdefault("warnings", []).append({
                "source": "scene_diversity_qa",
                "status": scene_diversity_report["status"],
                "policy": "minor_qa_report_only",
                "report_path": str(scene_diversity_report_path),
                "issues": scene_diversity_report.get("issues", []),
            })
            scene_diversity_for_gate = {
                **scene_diversity_report,
                "status": "WARN",
                "original_status": scene_diversity_report["status"],
                "policy": "minor_qa_report_only",
                "report_only": True,
            }

        visual_coverage_report = build_visual_coverage_report(script, story_blueprint, image_vision_qa_report, shot_plan_report, scene_diversity_for_gate)
        visual_coverage_report_path = _write_json_report(job_dir, "visual_coverage_report.json", visual_coverage_report)
        jobs[job_id]["visual_coverage_status"] = visual_coverage_report["status"]
        jobs[job_id]["visual_coverage_report_path"] = str(visual_coverage_report_path)
        if visual_coverage_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "visual_coverage"):
            raise RuntimeError(f"Visual Coverage QA failed: {visual_coverage_report['issues']}")

        score_report = build_cinematic_score_report(
            scene_state_ledger=scene_state_ledger,
            image_vision_qa_report=image_vision_qa_report,
            director_composition_qa_report=director_composition_qa_report,
            visual_style_drift_report=visual_style_drift_report,
            scene_transition_qa_report=scene_transition_qa_report,
            emotion_qa_report=emotion_qa_report,
            symbol_visual_consistency_report=symbol_visual_consistency_report,
            character_consistency_qa_report=character_consistency_qa_report,
            scene_importance_report=scene_importance_report,
            scene_diversity_report=scene_diversity_for_gate,
            visual_coverage_report=visual_coverage_report,
            story_density_report=story_density_report,
            scene_purpose_report=scene_purpose_report,
        )
        score_report_path = job_dir / "score_report.json"
        score_report.update({"score_report_path": str(score_report_path)})
        score_report_path.write_text(json.dumps(score_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["cinematic_score_status"] = score_report["status"]
        jobs[job_id]["score_report_path"] = str(score_report_path)
        if score_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "cinematic_score"):
            raise RuntimeError(f"Cinematic Score Engine failed: {score_report['issues']}")

        director_report = build_director_report(score_report, scene_importance_report, shot_plan_report, emotion_curve_report, narrative_pacing_report, visual_memory_report)
        director_report_path = job_dir / "director_report.json"
        director_report.update({"director_report_path": str(director_report_path)})
        director_report_path.write_text(json.dumps(director_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["director_report_status"] = director_report["status"]
        jobs[job_id]["director_report_path"] = str(director_report_path)
        if director_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "director_report"):
            raise RuntimeError(f"Director Report failed: {director_report['issues']}")

        meaning_qa_report = build_meaning_qa_report(script, story_state_trace, theme_drift_qa_report)
        meaning_qa_report_path = job_dir / "meaning_qa_report.json"
        meaning_qa_report.update({"meaning_qa_report_path": str(meaning_qa_report_path)})
        meaning_qa_report_path.write_text(json.dumps(meaning_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["meaning_qa_status"] = meaning_qa_report["status"]
        jobs[job_id]["meaning_qa_report_path"] = str(meaning_qa_report_path)
        if meaning_qa_report["status"] != "PASS":
            jobs[job_id].setdefault("warnings", []).append({
                "source": "meaning_qa",
                "status": meaning_qa_report["status"],
                "policy": "minor_qa_report_only",
                "report_path": str(meaning_qa_report_path),
                "issues": meaning_qa_report.get("meaning_issues", []),
            })
            meaning_qa_report = {
                **meaning_qa_report,
                "status": "WARN",
                "original_status": meaning_qa_report["status"],
                "policy": "minor_qa_report_only",
                "report_only": True,
            }

        final_story_qa_report = build_final_story_qa_report(
            script=script,
            trace=story_state_trace,
            image_vision_report=image_vision_qa_report,
            character_consistency_report=character_consistency_qa_report,
            story_continuity_report=story_continuity_qa_report,
            duration_structure_qa_report=duration_structure_qa_report,
            repetition_qa_report=repetition_qa_report,
            image_story_alignment_report=image_story_alignment_report,
            state_drift_report=state_drift_qa_report,
            object_lifetime_qa_report=object_lifetime_qa_report,
            scene_transition_qa_report=scene_transition_qa_report,
            theme_drift_report=theme_drift_qa_report,
            meaning_qa_report=meaning_qa_report,
            callback_qa_report=callback_qa_report,
            emotion_qa_report=emotion_qa_report,
            symbol_visual_consistency_report=symbol_visual_consistency_report,
            director_composition_qa_report=director_composition_qa_report,
            visual_style_drift_report=visual_style_drift_report,
            score_report=score_report,
            scene_importance_report=scene_importance_report,
            shot_plan_report=shot_plan_report,
            emotion_curve_report=emotion_curve_report,
            narrative_pacing_report=narrative_pacing_report,
            visual_memory_report=visual_memory_report,
            director_report=director_report,
            event_dependency_report=event_dependency_report,
            story_density_report=story_density_report,
            scene_purpose_report=scene_purpose_report,
            director_memory_report=director_memory_report,
            scene_diversity_report=scene_diversity_for_gate,
            visual_coverage_report=visual_coverage_report,
        )
        final_story_qa_report_path = job_dir / "final_story_qa_report.json"
        final_story_qa_report.update({"final_story_qa_report_path": str(final_story_qa_report_path)})
        final_story_qa_report_path.write_text(
            json.dumps(final_story_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs[job_id]["final_story_qa_status"] = final_story_qa_report["status"]
        jobs[job_id]["final_story_qa_report_path"] = str(final_story_qa_report_path)
        if final_story_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "final_story"):
            raise RuntimeError(f"Final Story QA failed: {final_story_qa_report['issues']}")

        # Convert image paths to relative web URLs for client preview
        relative_urls = [f"/outputs/{job_id}/images/{p.name}" for p in image_paths]
        yield SSEEvent(
            step=JobStep.IMAGES,
            progress=50.0,
            message=f"✅ {len(image_paths)}개 이미지 생성 완료",
            data={"images": relative_urls},
        )

        # ══════════════════════════════════════════════════════════
        # Step 3: TTS Audio Generation (Paragraph-level speech with timestamps)
        # ══════════════════════════════════════════════════════════
        yield SSEEvent(
            step=JobStep.TTS,
            progress=55.0,
            message=f"🎙️ {len(script.scenes)}개 장면 나레이션을 생성합니다...",
        )

        audio_results = await generate_all_audio_with_timestamps(
            scenes=script.scenes,
            job_dir=job_dir,
            language=request.language,
            voice_id=voice_id,
        )

        audio_data = []
        for scene, audio in zip(script.scenes, audio_results):
            text = scene.narration or ""
            is_emotional = getattr(scene, "visual_tone", "neutral") == "emotional"
            audio_path = Path(audio["path"])

            # Trim trailing silence from raw audio file to allow precise pacing control
            from app.utils.ffmpeg_helpers import trim_trailing_silence_from_audio
            await trim_trailing_silence_from_audio(audio_path)
            from app.services.tts_generator import get_audio_duration
            original_duration = get_audio_duration(audio_path)

            visual_tone = getattr(scene, "visual_tone", "neutral")

            # Speed up the audio if voice_speed_factor is configured
            speed_factor = request.voice_speed_factor
            if speed_factor != 1.0:
                logger.info(f"Speeding up audio by factor {speed_factor}...")
                from app.utils.ffmpeg_helpers import change_audio_speed
                await change_audio_speed(audio_path, speed_factor)
                original_duration = original_duration / speed_factor
                # Scale alignment timestamps
                if audio.get("alignment"):
                    alignment = audio["alignment"]
                    if "character_start_times_seconds" in alignment:
                        alignment["character_start_times_seconds"] = [
                            t / speed_factor for t in alignment["character_start_times_seconds"]
                        ]
                    if "character_end_times_seconds" in alignment:
                        alignment["character_end_times_seconds"] = [
                            t / speed_factor for t in alignment["character_end_times_seconds"]
                        ]

            # 씬 간격과 대사 진입이 자연스럽도록 pre-pause와 post-pause 추가 (어린왕자.mp4 pacing 모방)
            if scene.scene_number == 1:
                # 후킹 씬: 첫 장면(0~3초)에 바로 대사가 나오도록 pre_pause 최소화
                pre_pause = 0.05
                # 후킹 후 본편(Scene 2) 대사 진입 전까지 0.5초 여백을 수학적으로 보장
                # gap = post_pause - crossfade_duration + pre_pause_2 = 0.5
                if request.use_crossfade:
                    cf_dur = request.crossfade_duration
                    next_pre_pause = cf_dur + 0.20
                    post_pause = max(0.1, round(0.5 + cf_dur - next_pre_pause, 2))
                else:
                    next_pre_pause = getattr(settings, "pre_pause_seconds", 0.05)
                    post_pause = max(0.1, round(0.5 - next_pre_pause, 2))
            else:
                # Pacing follows the NARRATION, not a fixed per-scene target. Each
                # scene lasts about as long as its narration plus the minimal gap
                # needed for a clean transition — so a short line moves on to the
                # next image instead of holding on a frozen frame (the old
                # target_scene_dur padding could add multiple seconds of silence).
                if request.use_crossfade:
                    # Next scene's narration starts 0.2s after the transition completes.
                    pre_pause = request.crossfade_duration + 0.20
                    # Only enough tail to cover the crossfade so this narration does
                    # not bleed into the next scene; no target-filling silence.
                    post_pause = request.crossfade_duration
                else:
                    pre_pause = getattr(settings, "pre_pause_seconds", 0.05)
                    post_pause = getattr(settings, "post_pause_seconds_min", 0.15)


            if pre_pause > 0.0 or post_pause > 0.0:
                logger.info(f"Adding pre-pause {pre_pause}s and post-pause {post_pause}s silence to scene {scene.scene_number}...")
                from app.utils.ffmpeg_helpers import pad_audio_with_silence
                await pad_audio_with_silence(audio_path, pre_pause, post_pause)
            from app.services.tts_generator import get_audio_duration
            audio["duration"] = get_audio_duration(audio_path)
            speed_label = f"(sped-up by {speed_factor}x)" if speed_factor != 1.0 else "(no speed change)"
            logger.info(f"Scene {scene.scene_number} duration adjusted from {original_duration:.2f}s {speed_label} to {audio['duration']:.2f}s")

            is_cjk_flag = _is_cjk(text)
            max_len = _get_subtitle_card_max_len(scene_number=scene.scene_number, is_cjk=is_cjk_flag)

            phrases = _split_text_into_phrases(text, max_len=max_len)
            aligned = _align_subtitles(
                text=text,
                phrases=phrases,
                alignment=audio.get("alignment"),
                total_duration=original_duration
            )
            # Shifts subtitle timings forward by pre_pause so they stay perfectly in sync with voice entry
            logger.info(
                "[KOREAN_TRACE] SubtitleSpec input texts scene=%s repr=%r ascii=%s",
                scene.scene_number,
                [a["text"] for a in aligned],
                ascii([a["text"] for a in aligned]),
            )
            subtitles = [
                SubtitleSpec(
                    text=a["text"],
                    start_time=a["start"] + pre_pause,
                    end_time=a["end"] + pre_pause
                )
                for a in aligned
            ]
            if subtitles:
                subtitles[-1].end_time = audio["duration"]

            audio_data.append({
                "path": str(audio_path),
                "duration": audio["duration"],
                "scene_number": audio["scene_number"],
                "subtitles": subtitles,
            })

        all_subtitles = [sub for audio in audio_data for sub in audio.get("subtitles", [])]
        subtitle_qa_report = _write_subtitle_qa_report(
            job_dir=job_dir,
            subtitles=all_subtitles,
            max_len=9,
        )
        jobs[job_id]["subtitle_qa_status"] = subtitle_qa_report["sheets_status"]

        total_audio_duration = sum(a["duration"] for a in audio_data)
        yield SSEEvent(
            step=JobStep.TTS,
            progress=70.0,
            message=f"✅ 나레이션 생성 완료 (총 {total_audio_duration:.1f}초)",
        )

        # ══════════════════════════════════════════════════════════
        # Step 4: Video Rendering (FFmpeg)
        # ══════════════════════════════════════════════════════════
        yield SSEEvent(
            step=JobStep.RENDER,
            progress=75.0,
            message="🎬 영상을 렌더링합니다... (Ken Burns 효과 + 문장 단위 중앙 자막 합성)",
        )

        async def on_render_progress(current: int, total: int):
            pct = 75.0 + (current / total) * 20.0  # 75% → 95%

        final_video = await compose_video(
            scenes=script.scenes,
            image_paths=image_paths,
            audio_data=audio_data,
            job_dir=job_dir,
            on_progress=on_render_progress,
            bgm_name=request.bgm_name,
            use_crossfade=request.use_crossfade,
            crossfade_duration=request.crossfade_duration,
        )
        final_mp4_qa_report = build_final_mp4_qa_report(
            mp4_path=final_video,
            subtitles=all_subtitles,
            job_dir=job_dir,
            max_len=9,
        )
        final_mp4_qa_report.update({
            "story_continuity_qa_status": story_continuity_qa_report["status"],
            "story_continuity_qa_report_path": story_continuity_qa_report["story_continuity_qa_report_path"],
            "story_state_trace_path": story_continuity_qa_report["story_state_trace_path"],
            "story_state_ledger_path": story_continuity_qa_report["story_state_ledger_path"],
            "story_state_timeline_path": story_continuity_qa_report["story_state_timeline_path"],
            "image_vision_qa_status": image_vision_qa_report["status"],
            "image_vision_qa_report_path": str(image_vision_qa_report_path),
            "state_drift_qa_status": state_drift_qa_report["status"],
            "state_drift_qa_report_path": str(state_drift_qa_report_path),
            "character_consistency_qa_status": character_consistency_qa_report["status"],
            "character_consistency_qa_report_path": str(character_consistency_qa_report_path),
            "final_story_qa_status": final_story_qa_report["status"],
            "final_story_qa_report_path": str(final_story_qa_report_path),
        })
        final_mp4_qa_report_path = job_dir / "final_mp4_qa_report.json"
        final_mp4_qa_report_path.write_text(
            json.dumps(final_mp4_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        final_cinematic_score_report = _write_final_cinematic_score_report(
            job_dir=job_dir,
            job_id=job_id,
            local_vars=locals(),
            script=script,
            audio_results=audio_results,
            subtitles=all_subtitles,
            qa_capabilities=qa_capabilities,
            ruleset=selected_ruleset,
        )
        if final_mp4_qa_report["status"] != "PASS":
            raise RuntimeError(f"Final MP4 QA failed: {final_mp4_qa_report['issues']}")

        subtitle_qa_report.update({
            "mp4_path": str(final_video),
            "capture_path": final_mp4_qa_report["capture_paths"][0] if final_mp4_qa_report["capture_paths"] else None,
            "capture_paths": final_mp4_qa_report["capture_paths"],
            "final_mp4_qa_status": final_mp4_qa_report["status"],
            "final_mp4_qa_report_path": str(final_mp4_qa_report_path),
            "story_continuity_qa_status": story_continuity_qa_report["status"],
            "story_continuity_qa_report_path": story_continuity_qa_report["story_continuity_qa_report_path"],
            "story_state_trace_path": story_continuity_qa_report["story_state_trace_path"],
            "story_state_ledger_path": story_continuity_qa_report["story_state_ledger_path"],
            "story_state_timeline_path": story_continuity_qa_report["story_state_timeline_path"],
            "image_vision_qa_status": image_vision_qa_report["status"],
            "image_vision_qa_report_path": str(image_vision_qa_report_path),
            "state_drift_qa_status": state_drift_qa_report["status"],
            "state_drift_qa_report_path": str(state_drift_qa_report_path),
            "character_consistency_qa_status": character_consistency_qa_report["status"],
            "character_consistency_qa_report_path": str(character_consistency_qa_report_path),
            "final_story_qa_status": final_story_qa_report["status"],
            "final_story_qa_report_path": str(final_story_qa_report_path),
            "render_status": "render_verified",
        })
        subtitle_qa_report_path = job_dir / "subtitle_qa_report.json"
        subtitle_qa_report_path.write_text(
            json.dumps(subtitle_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # ══════════════════════════════════════════════════════════
        # Complete
        # ══════════════════════════════════════════════════════════
        result_url = f"/api/jobs/{job_id}/download"

        # Calculate final stats
        final_size_mb = final_video.stat().st_size / (1024 * 1024)

        desc, tags = generate_metadata_from_script(script)
        jobs[job_id].update({
            "status": JobStep.COMPLETED,
            "result_url": result_url,
            "download_url": result_url,
            "video_path": str(final_video),
            "final_mp4_path": str(final_video),
            "subtitle_qa_status": subtitle_qa_report.get("sheets_status"),
            "story_continuity_qa_status": story_continuity_qa_report.get("status"),
            "story_continuity_qa_report_path": story_continuity_qa_report.get("story_continuity_qa_report_path"),
            "story_state_trace_path": story_continuity_qa_report.get("story_state_trace_path"),
            "story_state_ledger_path": story_continuity_qa_report.get("story_state_ledger_path"),
            "story_state_timeline_path": story_continuity_qa_report.get("story_state_timeline_path"),
            "image_vision_qa_status": image_vision_qa_report.get("status"),
            "image_vision_qa_report_path": str(image_vision_qa_report_path),
            "render_status": subtitle_qa_report.get("render_status"),
            "subtitle_qa_report_path": str(subtitle_qa_report_path),
            "title": script.title,
            "description": desc,
            "hashtags": tags,
            "num_scenes": len(script.scenes),
            "total_duration": total_audio_duration,
            "file_size_mb": round(final_size_mb, 1),
        })

        yield SSEEvent(
            step=JobStep.COMPLETED,
            progress=100.0,
            message=(
                f"🎉 숏폼 영상이 완성되었습니다! "
                f"({len(script.scenes)}컷, {total_audio_duration:.0f}초, "
                f"{final_size_mb:.1f}MB)"
            ),
            result_url=result_url,
            data={
                "job_id": job_id,
                "status": "completed",
                "subtitle_qa_status": jobs[job_id].get("subtitle_qa_status"),
                "story_continuity_qa_status": jobs[job_id].get("story_continuity_qa_status"),
                "story_continuity_qa_report_path": jobs[job_id].get("story_continuity_qa_report_path"),
                "story_state_trace_path": jobs[job_id].get("story_state_trace_path"),
                "story_state_ledger_path": jobs[job_id].get("story_state_ledger_path"),
                "story_state_timeline_path": jobs[job_id].get("story_state_timeline_path"),
                "image_vision_qa_status": jobs[job_id].get("image_vision_qa_status"),
                "image_vision_qa_report_path": jobs[job_id].get("image_vision_qa_report_path"),
                "render_status": jobs[job_id].get("render_status"),
                "download_url": result_url,
                "final_mp4_path": str(final_video),
                "subtitle_qa_report_path": str(subtitle_qa_report_path),
                "error": None,
            },
        )

    except Exception as e:
        logger.exception(f"Pipeline failed for job {job_id}")
        if job_id not in jobs:
            jobs[job_id] = {}
        try:
            repair_reports = _collect_available_reports(locals())
            if repair_reports:
                auto_repair_plan = build_auto_repair_plan(
                    repair_reports,
                    story_blueprint=locals().get("story_blueprint"),
                    script=locals().get("script"),
                    scene_state_ledger=locals().get("scene_state_ledger"),
                    image_paths=locals().get("image_paths"),
                )
                auto_repair_plan_path = _write_json_report(job_dir, "auto_repair_plan.json", auto_repair_plan)
                jobs[job_id]["auto_repair_plan_path"] = str(auto_repair_plan_path)
                jobs[job_id]["auto_repair_status"] = auto_repair_plan["status"]
        except Exception:
            logger.exception("Failed to build auto repair plan after pipeline error")
        jobs[job_id].update({
            "status": JobStep.FAILED,
            "subtitle_qa_status": jobs[job_id].get("subtitle_qa_status", "subtitle_qa_failed"),
            "story_continuity_qa_status": jobs[job_id].get("story_continuity_qa_status", "story_continuity_qa_failed"),
            "image_vision_qa_status": jobs[job_id].get("image_vision_qa_status", "image_vision_qa_failed"),
            "render_status": jobs[job_id].get("render_status", "render_failed"),
            "error": str(e),
        })

        yield SSEEvent(
            step=JobStep.FAILED,
            progress=0.0,
            message=f"❌ 오류 발생: {str(e)[:200]}",
            error=str(e),
            data={
                "job_id": job_id,
                "status": "failed",
                "subtitle_qa_status": jobs[job_id].get("subtitle_qa_status"),
                "story_continuity_qa_status": jobs[job_id].get("story_continuity_qa_status"),
                "story_continuity_qa_report_path": jobs[job_id].get("story_continuity_qa_report_path"),
                "story_state_trace_path": jobs[job_id].get("story_state_trace_path"),
                "story_state_ledger_path": jobs[job_id].get("story_state_ledger_path"),
                "story_state_timeline_path": jobs[job_id].get("story_state_timeline_path"),
                "image_vision_qa_status": jobs[job_id].get("image_vision_qa_status"),
                "image_vision_qa_report_path": jobs[job_id].get("image_vision_qa_report_path"),
                "render_status": jobs[job_id].get("render_status"),
                "download_url": None,
                "final_mp4_path": jobs[job_id].get("final_mp4_path") or jobs[job_id].get("video_path"),
                "subtitle_qa_report_path": jobs[job_id].get("subtitle_qa_report_path"),
                "error": str(e),
            },
        )


async def run_pipeline_from_json(
    script_data: dict,
    voice_id: Optional[str] = None,
    language: str = "ko",
    bgm_name: Optional[str] = "moonlight",
    use_crossfade: bool = True,
    crossfade_duration: float = 0.4,
    visual_style: Optional[str] = None,
    voice_speed_factor: float = 1.0,
) -> AsyncGenerator[SSEEvent, None]:
    """
    Run the pipeline from a pre-built script JSON (skip Step 1).
    Useful when the user already has a script and wants to
    generate images + audio + video only.
    """
    from app.models import ScriptScene

    job_id = str(uuid.uuid4())[:8]
    job_dir = Path(settings.output_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    jobs[job_id] = {"status": JobStep.QUEUED, "job_dir": str(job_dir), "job_id": job_id}

    try:
        # Parse the script
        title = script_data.get("title", "Untitled")
        character_sheet = script_data.get("character_sheet", "")
        scenes_raw = script_data.get("scenes", [])

        scenes = [
            ScriptScene(
                scene_number=s.get("scene_number", i + 1),
                narration=s.get("narration", ""),
                image_prompt=s.get("image_prompt", ""),
                duration_hint=s.get("duration_hint", 7.0),
                visual_tone=s.get("visual_tone", "neutral"),
            )
            for i, s in enumerate(scenes_raw)
        ]

        script = Script(title=title, character_sheet=character_sheet, scenes=scenes)
        total_hint_duration = int(round(sum(getattr(s, "duration_hint", 6.0) or 6.0 for s in scenes))) or max(60, len(scenes) * 6)
        manual_story_text = "\n".join(getattr(scene, "narration", "") or "" for scene in scenes)
        story_plan = build_story_plan(duration_seconds=total_hint_duration, topic=title, manual_story=manual_story_text)
        story_plan_path = _write_json_report(job_dir, "story_plan.json", story_plan)
        jobs[job_id]["story_plan_path"] = str(story_plan_path)
        event_dependency_graph = build_event_dependency_graph(story_plan)
        event_dependency_graph_path = _write_json_report(job_dir, "event_dependency_graph.json", event_dependency_graph)
        jobs[job_id]["event_dependency_graph_path"] = str(event_dependency_graph_path)
        story_blueprint = build_story_blueprint(duration_seconds=total_hint_duration, topic=title, story_plan=story_plan)
        if story_blueprint.get("target_scene_count") != len(scenes):
            story_blueprint = retarget_story_blueprint_to_scene_count(story_blueprint, len(scenes), total_hint_duration)
        story_blueprint_path = job_dir / "story_blueprint.json"
        story_blueprint_path.write_text(json.dumps(story_blueprint, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["story_blueprint_path"] = str(story_blueprint_path)

        # Save script JSON
        script_path = job_dir / "script.json"
        script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")

        story_state_trace, story_continuity_qa_report, scene_continuity_prompts, scene_state_ledger = await _write_story_continuity_artifacts(
            script=script,
            topic=title,
            job_dir=job_dir,
            story_blueprint=story_blueprint,
            continuity_advisory=True,  # JSON-import scripts are user-supplied → advisory
        )
        jobs[job_id]["story_continuity_qa_status"] = story_continuity_qa_report["status"]
        jobs[job_id]["story_continuity_qa_report_path"] = story_continuity_qa_report["story_continuity_qa_report_path"]
        jobs[job_id]["story_state_trace_path"] = story_continuity_qa_report["story_state_trace_path"]
        jobs[job_id]["story_state_ledger_path"] = story_continuity_qa_report["story_state_ledger_path"]
        jobs[job_id]["story_state_timeline_path"] = story_continuity_qa_report["story_state_timeline_path"]
        selected_ruleset = story_state_trace.get("ruleset") or story_blueprint.get("ruleset") or story_plan.get("ruleset")
        qa_capabilities = _profile_capabilities(selected_ruleset)
        jobs[job_id]["story_profile"] = selected_ruleset
        jobs[job_id]["qa_capabilities"] = qa_capabilities

        event_dependency_report = validate_event_dependency_graph(event_dependency_graph, story_blueprint=story_blueprint, story_state_trace=story_state_trace)
        event_dependency_report_path = _write_json_report(job_dir, "event_dependency_report.json", event_dependency_report)
        jobs[job_id]["event_dependency_status"] = event_dependency_report["status"]
        jobs[job_id]["event_dependency_report_path"] = str(event_dependency_report_path)
        if event_dependency_report["status"] != "PASS":
            raise RuntimeError(f"Event Dependency Graph failed: {event_dependency_report['issues']}")

        # Verbatim manual mode: the scene count follows the user's own text, so
        # duration/scene-count/length-structure QAs (which police AI-planned pacing)
        # are downgraded to advisory. The user explicitly chose "use my story as-is",
        # so a short story yielding a short video is intended, not an error.
        _verbatim_mode = bool(getattr(request, "manual_verbatim", False) and getattr(request, "story", None))

        duration_structure_qa_report = build_duration_structure_qa_report(story_blueprint, script, story_state_trace)
        duration_structure_qa_report_path = job_dir / "duration_structure_qa_report.json"
        duration_structure_qa_report.update({"duration_structure_qa_report_path": str(duration_structure_qa_report_path)})
        duration_structure_qa_report_path.write_text(json.dumps(duration_structure_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["duration_structure_qa_status"] = duration_structure_qa_report["status"]
        jobs[job_id]["duration_structure_qa_report_path"] = str(duration_structure_qa_report_path)
        if duration_structure_qa_report["status"] != "PASS":
            if _verbatim_mode:
                logger.warning("Verbatim mode: Duration Structure QA not PASS but advisory: %s", duration_structure_qa_report["issues"])
            else:
                raise RuntimeError(f"Duration Structure QA failed: {duration_structure_qa_report['issues']}")

        story_density_report = build_story_density_report(story_plan, story_blueprint, script, story_state_trace)
        story_density_report_path = _write_json_report(job_dir, "story_density_report.json", story_density_report)
        jobs[job_id]["story_density_status"] = story_density_report["status"]
        jobs[job_id]["story_density_report_path"] = str(story_density_report_path)
        if story_density_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "story_density") and not _verbatim_mode:
            raise RuntimeError(f"Story Density QA failed: {story_density_report['issues']}")

        scene_purpose_report = build_scene_purpose_report(story_blueprint, script, story_state_trace)
        scene_purpose_report_path = _write_json_report(job_dir, "scene_purpose_report.json", scene_purpose_report)
        jobs[job_id]["scene_purpose_status"] = scene_purpose_report["status"]
        jobs[job_id]["scene_purpose_report_path"] = str(scene_purpose_report_path)
        if scene_purpose_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "scene_purpose") and not _verbatim_mode:
            raise RuntimeError(f"Scene Purpose QA failed: {scene_purpose_report['issues']}")

        repetition_qa_report = build_repetition_qa_report(script, story_blueprint)
        repetition_qa_report_path = job_dir / "repetition_qa_report.json"
        repetition_qa_report.update({"repetition_qa_report_path": str(repetition_qa_report_path)})
        repetition_qa_report_path.write_text(json.dumps(repetition_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["repetition_qa_status"] = repetition_qa_report["status"]
        jobs[job_id]["repetition_qa_report_path"] = str(repetition_qa_report_path)
        if repetition_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "repetition"):
            raise RuntimeError(f"Repetition QA failed: {repetition_qa_report['issues']}")

        yield SSEEvent(
            step=JobStep.SCRIPT,
            progress=10.0,
            message=f"📋 대본 로딩 완료: '{title}' ({len(scenes)}개 장면)",
            data=_script_payload_for_client(script),
        )

        # ── Images ──
        yield SSEEvent(
            step=JobStep.IMAGES,
            progress=15.0,
            message=f"🎨 {len(scenes)}개 장면 이미지를 생성합니다...",
        )

        initial_director_memory_report = build_director_memory_report(story_blueprint, story_state_trace)
        initial_director_memory_report_path = _write_json_report(job_dir, "director_memory_initial_report.json", initial_director_memory_report)
        jobs[job_id]["director_memory_initial_report_path"] = str(initial_director_memory_report_path)
        image_prompt_constraints = _merge_scene_prompt_maps(scene_continuity_prompts, initial_director_memory_report.get("prompt_constraints_by_scene", {}))

        image_paths = await generate_scene_images(
            scenes=scenes,
            job_dir=job_dir,
            character_sheet=script.character_sheet,
            visual_style=visual_style,
            scene_continuity_prompts=image_prompt_constraints,
        )

        image_vision_qa_report = await build_image_vision_qa_report(
            scenes=scenes,
            image_paths=image_paths,
            scene_state_ledger=scene_state_ledger,
        )
        image_vision_qa_report_path = job_dir / "image_vision_qa_report.json"
        image_vision_qa_report.update({"image_vision_qa_report_path": str(image_vision_qa_report_path)})
        image_vision_qa_report_path.write_text(
            json.dumps(image_vision_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs[job_id]["image_vision_qa_status"] = image_vision_qa_report["status"]
        jobs[job_id]["image_vision_qa_report_path"] = str(image_vision_qa_report_path)
        # Happy Prince enforces vision QA strictly (proven asset fields). Structure-driven
        # stories treat vision asset drift as a soft warning so a single continuity miss
        # doesn't kill an unattended run; the report still records the FAIL for review.
        if image_vision_qa_report["status"] != "PASS":
            if _qa_enabled(qa_capabilities, "profile_specific_vision"):
                raise RuntimeError(f"Image Vision QA failed: {image_vision_qa_report['issues']}")
            logger.warning(
                "Image Vision QA reported issues (soft, ruleset=%s): %s",
                selected_ruleset, image_vision_qa_report["issues"],
            )

        image_story_alignment_report = build_image_story_alignment_report(script, story_blueprint, image_vision_qa_report, scene_state_ledger)
        image_story_alignment_report_path = job_dir / "image_story_alignment_report.json"
        image_story_alignment_report.update({"image_story_alignment_report_path": str(image_story_alignment_report_path)})
        image_story_alignment_report_path.write_text(json.dumps(image_story_alignment_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["image_story_alignment_status"] = image_story_alignment_report["status"]
        jobs[job_id]["image_story_alignment_report_path"] = str(image_story_alignment_report_path)
        if image_story_alignment_report["status"] != "PASS":
            raise RuntimeError(f"Image-Story Alignment QA failed: {image_story_alignment_report['issues']}")

        state_drift_qa_report = build_state_drift_qa_report(
            scene_state_ledger=scene_state_ledger,
            image_vision_qa_report=image_vision_qa_report,
            story_continuity_qa_report=story_continuity_qa_report,
        )
        state_drift_qa_report_path = job_dir / "state_drift_qa_report.json"
        state_drift_qa_report.update({"state_drift_qa_report_path": str(state_drift_qa_report_path)})
        state_drift_qa_report_path.write_text(
            json.dumps(state_drift_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs[job_id]["state_drift_qa_status"] = state_drift_qa_report["status"]
        jobs[job_id]["state_drift_qa_report_path"] = str(state_drift_qa_report_path)
        if state_drift_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "state_drift"):
            raise RuntimeError(f"State Drift QA failed: {state_drift_qa_report['issues']}")

        object_lifetime_qa_report = build_object_lifetime_qa_report(scene_state_ledger, image_vision_qa_report)
        object_lifetime_qa_report_path = job_dir / "object_lifetime_qa_report.json"
        object_lifetime_qa_report.update({"object_lifetime_qa_report_path": str(object_lifetime_qa_report_path)})
        object_lifetime_qa_report_path.write_text(json.dumps(object_lifetime_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["object_lifetime_qa_status"] = object_lifetime_qa_report["status"]
        jobs[job_id]["object_lifetime_qa_report_path"] = str(object_lifetime_qa_report_path)
        if object_lifetime_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "object_lifetime"):
            raise RuntimeError(f"Object Lifetime QA failed: {object_lifetime_qa_report['issues']}")

        scene_transition_timeline = build_scene_transition_timeline_artifact(story_state_trace, script)
        scene_transition_qa_report = build_scene_transition_qa_report(scene_transition_timeline, image_vision_qa_report)
        scene_transition_qa_report_path = job_dir / "scene_transition_qa_report.json"
        scene_transition_qa_report.update({"scene_transition_qa_report_path": str(scene_transition_qa_report_path)})
        scene_transition_qa_report_path.write_text(json.dumps(scene_transition_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["scene_transition_qa_status"] = scene_transition_qa_report["status"]
        jobs[job_id]["scene_transition_qa_report_path"] = str(scene_transition_qa_report_path)
        if scene_transition_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "scene_transition"):
            raise RuntimeError(f"Scene Transition QA failed: {scene_transition_qa_report['issues']}")

        theme_drift_qa_report = build_theme_drift_qa_report(script, scene_state_ledger)
        theme_drift_qa_report_path = job_dir / "theme_drift_qa_report.json"
        theme_drift_qa_report.update({"theme_drift_qa_report_path": str(theme_drift_qa_report_path)})
        theme_drift_qa_report_path.write_text(json.dumps(theme_drift_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["theme_drift_qa_status"] = theme_drift_qa_report["status"]
        jobs[job_id]["theme_drift_qa_report_path"] = str(theme_drift_qa_report_path)
        if theme_drift_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "theme_drift"):
            raise RuntimeError(f"Theme Drift QA failed: {theme_drift_qa_report['issues']}")

        callback_qa_report = build_callback_qa_report(script, story_state_trace)
        callback_qa_report_path = job_dir / "callback_qa_report.json"
        callback_qa_report.update({"callback_qa_report_path": str(callback_qa_report_path)})
        callback_qa_report_path.write_text(json.dumps(callback_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["callback_qa_status"] = callback_qa_report["status"]
        jobs[job_id]["callback_qa_report_path"] = str(callback_qa_report_path)
        if callback_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "callback"):
            raise RuntimeError(f"Callback QA failed: {callback_qa_report['callback_issues']}")

        emotion_qa_report = build_emotion_qa_report(script, story_state_trace)
        emotion_qa_report_path = job_dir / "emotion_qa_report.json"
        emotion_qa_report.update({"emotion_qa_report_path": str(emotion_qa_report_path)})
        emotion_qa_report_path.write_text(json.dumps(emotion_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["emotion_qa_status"] = emotion_qa_report["status"]
        jobs[job_id]["emotion_qa_report_path"] = str(emotion_qa_report_path)
        if emotion_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "emotion"):
            raise RuntimeError(f"Emotion QA failed: {emotion_qa_report['emotion_issues']}")

        symbol_visual_consistency_report = build_symbol_visual_consistency_report(scene_state_ledger, image_vision_qa_report)
        symbol_visual_consistency_report_path = job_dir / "symbol_visual_consistency_report.json"
        symbol_visual_consistency_report.update({"symbol_visual_consistency_report_path": str(symbol_visual_consistency_report_path)})
        symbol_visual_consistency_report_path.write_text(json.dumps(symbol_visual_consistency_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["symbol_visual_consistency_status"] = symbol_visual_consistency_report["status"]
        jobs[job_id]["symbol_visual_consistency_report_path"] = str(symbol_visual_consistency_report_path)
        if symbol_visual_consistency_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "symbol_visual_consistency"):
            raise RuntimeError(f"Symbol Visual Consistency QA failed: {symbol_visual_consistency_report['issues']}")

        character_consistency_qa_report = await build_character_consistency_qa_report(
            script=script,
            image_paths=image_paths,
            topic=request.topic if 'request' in locals() else title,
        )
        character_consistency_qa_report_path = job_dir / "character_consistency_qa_report.json"
        character_consistency_qa_report.update({"character_consistency_qa_report_path": str(character_consistency_qa_report_path)})
        character_consistency_qa_report_path.write_text(
            json.dumps(character_consistency_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs[job_id]["character_consistency_qa_status"] = character_consistency_qa_report["status"]
        jobs[job_id]["character_consistency_qa_report_path"] = str(character_consistency_qa_report_path)
        if character_consistency_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "character_consistency"):
            raise RuntimeError(f"Character Consistency QA failed: {character_consistency_qa_report['issues']}")

        director_composition_timeline = build_director_composition_timeline_artifact(story_state_trace, script)
        director_composition_qa_report = build_director_composition_qa_report(director_composition_timeline, image_vision_qa_report)
        director_composition_qa_report_path = job_dir / "director_composition_qa_report.json"
        director_composition_qa_report.update({"director_composition_qa_report_path": str(director_composition_qa_report_path)})
        director_composition_qa_report_path.write_text(json.dumps(director_composition_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["director_composition_qa_status"] = director_composition_qa_report["status"]
        jobs[job_id]["director_composition_qa_report_path"] = str(director_composition_qa_report_path)
        if director_composition_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "director_composition"):
            raise RuntimeError(f"Director Composition QA failed: {director_composition_qa_report['issues']}")

        visual_style_timeline = build_visual_style_timeline_artifact(story_state_trace, script, request.visual_style if 'request' in locals() else None)
        visual_style_drift_report = build_visual_style_drift_report(image_vision_qa_report, visual_style_timeline, request.visual_style if 'request' in locals() else None)
        visual_style_drift_report_path = job_dir / "visual_style_drift_report.json"
        visual_style_drift_report.update({"visual_style_drift_report_path": str(visual_style_drift_report_path)})
        visual_style_drift_report_path.write_text(json.dumps(visual_style_drift_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["visual_style_drift_status"] = visual_style_drift_report["status"]
        jobs[job_id]["visual_style_drift_report_path"] = str(visual_style_drift_report_path)
        if visual_style_drift_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "visual_style_drift"):
            raise RuntimeError(f"Visual Style Drift QA failed: {visual_style_drift_report['issues']}")

        scene_importance_report = build_scene_importance_report(scene_state_ledger, story_blueprint)
        scene_importance_report_path = job_dir / "scene_importance_report.json"
        scene_importance_report.update({"scene_importance_report_path": str(scene_importance_report_path)})
        scene_importance_report_path.write_text(json.dumps(scene_importance_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["scene_importance_status"] = scene_importance_report["status"]
        jobs[job_id]["scene_importance_report_path"] = str(scene_importance_report_path)
        if scene_importance_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "scene_importance"):
            raise RuntimeError(f"Scene Importance Engine failed: {scene_importance_report['issues']}")

        shot_plan_report = build_shot_plan_report(scene_state_ledger, scene_importance_report, image_vision_qa_report)
        shot_plan_report_path = job_dir / "shot_plan_report.json"
        shot_plan_report.update({"shot_plan_report_path": str(shot_plan_report_path)})
        shot_plan_report_path.write_text(json.dumps(shot_plan_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["shot_plan_status"] = shot_plan_report["status"]
        jobs[job_id]["shot_plan_report_path"] = str(shot_plan_report_path)
        if shot_plan_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "shot_plan"):
            raise RuntimeError(f"Shot Planner failed: {shot_plan_report['issues']}")

        emotion_curve_report = build_emotion_curve_report(story_state_trace, emotion_qa_report, story_blueprint=story_blueprint)
        emotion_curve_report_path = job_dir / "emotion_curve_report.json"
        emotion_curve_report.update({"emotion_curve_report_path": str(emotion_curve_report_path)})
        emotion_curve_report_path.write_text(json.dumps(emotion_curve_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["emotion_curve_status"] = emotion_curve_report["status"]
        jobs[job_id]["emotion_curve_report_path"] = str(emotion_curve_report_path)
        if emotion_curve_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "emotion_curve"):
            raise RuntimeError(f"Emotion Curve Engine failed: {emotion_curve_report['issues']}")

        narrative_pacing_report = build_narrative_pacing_report(scene_state_ledger, scene_importance_report, shot_plan_report, story_blueprint)
        narrative_pacing_report_path = job_dir / "narrative_pacing_report.json"
        narrative_pacing_report.update({"narrative_pacing_report_path": str(narrative_pacing_report_path)})
        narrative_pacing_report_path.write_text(json.dumps(narrative_pacing_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["narrative_pacing_status"] = narrative_pacing_report["status"]
        jobs[job_id]["narrative_pacing_report_path"] = str(narrative_pacing_report_path)
        if narrative_pacing_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "narrative_pacing"):
            raise RuntimeError(f"Narrative Pacing Engine failed: {narrative_pacing_report['issues']}")

        visual_memory_report = build_visual_memory_report(image_vision_qa_report, character_consistency_qa_report, visual_style_drift_report)
        visual_memory_report_path = job_dir / "visual_memory_report.json"
        visual_memory_report.update({"visual_memory_report_path": str(visual_memory_report_path)})
        visual_memory_report_path.write_text(json.dumps(visual_memory_report, ensure_ascii=False, indent=2), encoding="utf-8")
        visual_memory_timeline_path = job_dir / "visual_memory_timeline.json"
        visual_memory_timeline_path.write_text(json.dumps(build_visual_memory_timeline_artifact(visual_memory_report), ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["visual_memory_status"] = visual_memory_report["status"]
        jobs[job_id]["visual_memory_report_path"] = str(visual_memory_report_path)
        jobs[job_id]["visual_memory_timeline_path"] = str(visual_memory_timeline_path)
        if visual_memory_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "visual_memory"):
            raise RuntimeError(f"Visual Memory Engine failed: {visual_memory_report['issues']}")

        director_memory_report = build_director_memory_report(
            story_blueprint=story_blueprint,
            story_state_trace=story_state_trace,
            image_vision_qa_report=image_vision_qa_report,
            visual_memory_report=visual_memory_report,
            director_composition_qa_report=director_composition_qa_report,
            shot_plan_report=shot_plan_report,
            visual_style_drift_report=visual_style_drift_report,
        )
        director_memory_report_path = _write_json_report(job_dir, "director_memory_report.json", director_memory_report)
        jobs[job_id]["director_memory_status"] = director_memory_report["status"]
        jobs[job_id]["director_memory_report_path"] = str(director_memory_report_path)
        if director_memory_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "director_memory"):
            raise RuntimeError(f"Director Memory Engine failed: {director_memory_report['issues']}")

        scene_diversity_report = build_scene_diversity_report(script, story_blueprint, image_vision_qa_report, shot_plan_report, emotion_qa_report)
        scene_diversity_report_path = _write_json_report(job_dir, "scene_diversity_report.json", scene_diversity_report)
        jobs[job_id]["scene_diversity_status"] = scene_diversity_report["status"]
        jobs[job_id]["scene_diversity_report_path"] = str(scene_diversity_report_path)
        if scene_diversity_report["status"] != "PASS":
            raise RuntimeError(f"Scene Diversity QA failed: {scene_diversity_report['issues']}")

        visual_coverage_report = build_visual_coverage_report(script, story_blueprint, image_vision_qa_report, shot_plan_report, scene_diversity_report)
        visual_coverage_report_path = _write_json_report(job_dir, "visual_coverage_report.json", visual_coverage_report)
        jobs[job_id]["visual_coverage_status"] = visual_coverage_report["status"]
        jobs[job_id]["visual_coverage_report_path"] = str(visual_coverage_report_path)
        if visual_coverage_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "visual_coverage"):
            raise RuntimeError(f"Visual Coverage QA failed: {visual_coverage_report['issues']}")

        score_report = build_cinematic_score_report(
            scene_state_ledger=scene_state_ledger,
            image_vision_qa_report=image_vision_qa_report,
            director_composition_qa_report=director_composition_qa_report,
            visual_style_drift_report=visual_style_drift_report,
            scene_transition_qa_report=scene_transition_qa_report,
            emotion_qa_report=emotion_qa_report,
            symbol_visual_consistency_report=symbol_visual_consistency_report,
            character_consistency_qa_report=character_consistency_qa_report,
            scene_importance_report=scene_importance_report,
            scene_diversity_report=scene_diversity_report,
            visual_coverage_report=visual_coverage_report,
            story_density_report=story_density_report,
            scene_purpose_report=scene_purpose_report,
        )
        score_report_path = job_dir / "score_report.json"
        score_report.update({"score_report_path": str(score_report_path)})
        score_report_path.write_text(json.dumps(score_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["cinematic_score_status"] = score_report["status"]
        jobs[job_id]["score_report_path"] = str(score_report_path)
        if score_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "cinematic_score"):
            raise RuntimeError(f"Cinematic Score Engine failed: {score_report['issues']}")

        director_report = build_director_report(score_report, scene_importance_report, shot_plan_report, emotion_curve_report, narrative_pacing_report, visual_memory_report)
        director_report_path = job_dir / "director_report.json"
        director_report.update({"director_report_path": str(director_report_path)})
        director_report_path.write_text(json.dumps(director_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["director_report_status"] = director_report["status"]
        jobs[job_id]["director_report_path"] = str(director_report_path)
        if director_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "director_report"):
            raise RuntimeError(f"Director Report failed: {director_report['issues']}")

        meaning_qa_report = build_meaning_qa_report(script, story_state_trace, theme_drift_qa_report)
        meaning_qa_report_path = job_dir / "meaning_qa_report.json"
        meaning_qa_report.update({"meaning_qa_report_path": str(meaning_qa_report_path)})
        meaning_qa_report_path.write_text(json.dumps(meaning_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        jobs[job_id]["meaning_qa_status"] = meaning_qa_report["status"]
        jobs[job_id]["meaning_qa_report_path"] = str(meaning_qa_report_path)
        if meaning_qa_report["status"] != "PASS":
            jobs[job_id].setdefault("warnings", []).append({
                "source": "meaning_qa",
                "status": meaning_qa_report["status"],
                "policy": "minor_qa_report_only",
                "report_path": str(meaning_qa_report_path),
                "issues": meaning_qa_report.get("meaning_issues", []),
            })
            meaning_qa_report = {
                **meaning_qa_report,
                "status": "WARN",
                "original_status": meaning_qa_report["status"],
                "policy": "minor_qa_report_only",
                "report_only": True,
            }

        final_story_qa_report = build_final_story_qa_report(
            script=script,
            trace=story_state_trace,
            image_vision_report=image_vision_qa_report,
            character_consistency_report=character_consistency_qa_report,
            story_continuity_report=story_continuity_qa_report,
            duration_structure_qa_report=duration_structure_qa_report,
            repetition_qa_report=repetition_qa_report,
            image_story_alignment_report=image_story_alignment_report,
            state_drift_report=state_drift_qa_report,
            object_lifetime_qa_report=object_lifetime_qa_report,
            scene_transition_qa_report=scene_transition_qa_report,
            theme_drift_report=theme_drift_qa_report,
            meaning_qa_report=meaning_qa_report,
            callback_qa_report=callback_qa_report,
            emotion_qa_report=emotion_qa_report,
            symbol_visual_consistency_report=symbol_visual_consistency_report,
            director_composition_qa_report=director_composition_qa_report,
            visual_style_drift_report=visual_style_drift_report,
            score_report=score_report,
            scene_importance_report=scene_importance_report,
            shot_plan_report=shot_plan_report,
            emotion_curve_report=emotion_curve_report,
            narrative_pacing_report=narrative_pacing_report,
            visual_memory_report=visual_memory_report,
            director_report=director_report,
            event_dependency_report=event_dependency_report,
            story_density_report=story_density_report,
            scene_purpose_report=scene_purpose_report,
            director_memory_report=director_memory_report,
            scene_diversity_report=scene_diversity_report,
            visual_coverage_report=visual_coverage_report,
        )
        final_story_qa_report_path = job_dir / "final_story_qa_report.json"
        final_story_qa_report.update({"final_story_qa_report_path": str(final_story_qa_report_path)})
        final_story_qa_report_path.write_text(
            json.dumps(final_story_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs[job_id]["final_story_qa_status"] = final_story_qa_report["status"]
        jobs[job_id]["final_story_qa_report_path"] = str(final_story_qa_report_path)
        if final_story_qa_report["status"] != "PASS" and _qa_enabled(qa_capabilities, "final_story"):
            raise RuntimeError(f"Final Story QA failed: {final_story_qa_report['issues']}")

        # Convert image paths to relative web URLs for client preview
        relative_urls = [f"/outputs/{job_id}/images/{p.name}" for p in image_paths]
        yield SSEEvent(
            step=JobStep.IMAGES,
            progress=50.0,
            message=f"✅ {len(image_paths)}개 이미지 생성 완료",
            data={"images": relative_urls},
        )

        # ── TTS (Paragraph-level speech with timestamps) ──
        yield SSEEvent(
            step=JobStep.TTS,
            progress=55.0,
            message=f"🎙️ {len(scenes)}개 장면 나레이션을 생성합니다...",
        )

        audio_results = await generate_all_audio_with_timestamps(
            scenes=scenes,
            job_dir=job_dir,
            language=language,
            voice_id=voice_id,
        )

        audio_data = []
        for scene, audio in zip(scenes, audio_results):
            text = scene.narration or ""
            audio_path = Path(audio["path"])

            # Trim trailing silence from raw audio file to allow precise pacing control
            from app.utils.ffmpeg_helpers import trim_trailing_silence_from_audio
            await trim_trailing_silence_from_audio(audio_path)
            from app.services.tts_generator import get_audio_duration
            original_duration = get_audio_duration(audio_path)

            visual_tone = getattr(scene, "visual_tone", "neutral")

            # Speed up the audio if voice_speed_factor is configured
            speed_factor = voice_speed_factor
            if speed_factor != 1.0:
                logger.info(f"Speeding up audio by factor {speed_factor}...")
                from app.utils.ffmpeg_helpers import change_audio_speed
                await change_audio_speed(audio_path, speed_factor)
                original_duration = original_duration / speed_factor
                # Scale alignment timestamps
                if audio.get("alignment"):
                    alignment = audio["alignment"]
                    if "character_start_times_seconds" in alignment:
                        alignment["character_start_times_seconds"] = [
                            t / speed_factor for t in alignment["character_start_times_seconds"]
                        ]
                    if "character_end_times_seconds" in alignment:
                        alignment["character_end_times_seconds"] = [
                            t / speed_factor for t in alignment["character_end_times_seconds"]
                        ]

            # 씬 간격과 대사 진입이 자연스럽도록 pre-pause와 post-pause 추가 (어린왕자.mp4 pacing 모방)
            if scene.scene_number == 1:
                # 후킹 씬: 첫 장면(0~3초)에 바로 대사가 나오도록 pre_pause 최소화
                pre_pause = 0.05
                # 후킹 후 본편(Scene 2) 대사 진입 전까지 0.5초 여백을 수학적으로 보장
                # gap = post_pause - crossfade_duration + pre_pause_2 = 0.5
                if use_crossfade:
                    cf_dur = crossfade_duration
                    next_pre_pause = cf_dur + 0.20
                    post_pause = max(0.1, round(0.5 + cf_dur - next_pre_pause, 2))
                else:
                    next_pre_pause = getattr(settings, "pre_pause_seconds", 0.05)
                    post_pause = max(0.1, round(0.5 - next_pre_pause, 2))
            else:
                # Pacing follows the NARRATION, not a fixed per-scene target: each
                # scene lasts about as long as its narration plus the minimal gap
                # for a clean transition, so a short line advances to the next image
                # instead of holding on a frozen frame.
                if use_crossfade:
                    # Next scene's narration starts 0.2s after the transition completes.
                    pre_pause = crossfade_duration + 0.20
                    # Only enough tail to cover the crossfade (no target-filling silence).
                    post_pause = crossfade_duration
                else:
                    pre_pause = getattr(settings, "pre_pause_seconds", 0.05)
                    post_pause = getattr(settings, "post_pause_seconds_min", 0.15)

            if pre_pause > 0.0 or post_pause > 0.0:
                logger.info(f"Adding pre-pause {pre_pause}s and post-pause {post_pause}s silence to scene {scene.scene_number}...")
                from app.utils.ffmpeg_helpers import pad_audio_with_silence
                await pad_audio_with_silence(audio_path, pre_pause, post_pause)
            from app.services.tts_generator import get_audio_duration
            audio["duration"] = get_audio_duration(audio_path)
            logger.info(f"Scene {scene.scene_number} duration adjusted from {original_duration:.2f}s (sped-up) to {audio['duration']:.2f}s")

            is_cjk_flag = _is_cjk(text)
            max_len = _get_subtitle_card_max_len(scene_number=scene.scene_number, is_cjk=is_cjk_flag)

            phrases = _split_text_into_phrases(text, max_len=max_len)
            aligned = _align_subtitles(
                text=text,
                phrases=phrases,
                alignment=audio.get("alignment"),
                total_duration=original_duration
            )
            # Shifts subtitle timings forward by pre_pause so they stay perfectly in sync with voice entry
            logger.info(
                "[KOREAN_TRACE] SubtitleSpec input texts scene=%s repr=%r ascii=%s",
                scene.scene_number,
                [a["text"] for a in aligned],
                ascii([a["text"] for a in aligned]),
            )
            subtitles = [
                SubtitleSpec(
                    text=a["text"],
                    start_time=a["start"] + pre_pause,
                    end_time=a["end"] + pre_pause
                )
                for a in aligned
            ]
            if subtitles:
                subtitles[-1].end_time = audio["duration"]

            audio_data.append({
                "path": str(audio_path),
                "duration": audio["duration"],
                "scene_number": audio["scene_number"],
                "subtitles": subtitles,
            })

        all_subtitles = [sub for audio in audio_data for sub in audio.get("subtitles", [])]
        subtitle_qa_report = _write_subtitle_qa_report(
            job_dir=job_dir,
            subtitles=all_subtitles,
            max_len=9,
        )
        jobs[job_id]["subtitle_qa_status"] = subtitle_qa_report["sheets_status"]

        total_audio_duration = sum(a["duration"] for a in audio_data)
        yield SSEEvent(
            step=JobStep.TTS,
            progress=70.0,
            message=f"✅ 나레이션 생성 완료 (총 {total_audio_duration:.1f}초)",
        )

        # ── Render ──
        yield SSEEvent(
            step=JobStep.RENDER,
            progress=75.0,
            message="🎬 영상을 렌더링합니다... (Ken Burns 효과 + 문장 단위 중앙 자막 합성)",
        )

        final_video = await compose_video(
            scenes=scenes,
            image_paths=image_paths,
            audio_data=audio_data,
            job_dir=job_dir,
            bgm_name=bgm_name,
            use_crossfade=use_crossfade,
            crossfade_duration=crossfade_duration,
        )
        subtitle_qa_report.update({
            "mp4_path": str(final_video),
            "story_continuity_qa_status": story_continuity_qa_report["status"],
            "story_continuity_qa_report_path": story_continuity_qa_report["story_continuity_qa_report_path"],
            "story_state_trace_path": story_continuity_qa_report["story_state_trace_path"],
            "story_state_ledger_path": story_continuity_qa_report["story_state_ledger_path"],
            "story_state_timeline_path": story_continuity_qa_report["story_state_timeline_path"],
            "image_vision_qa_status": image_vision_qa_report["status"],
            "image_vision_qa_report_path": str(image_vision_qa_report_path),
            "state_drift_qa_status": state_drift_qa_report["status"],
            "state_drift_qa_report_path": str(state_drift_qa_report_path),
            "character_consistency_qa_status": character_consistency_qa_report["status"],
            "character_consistency_qa_report_path": str(character_consistency_qa_report_path),
            "final_story_qa_status": final_story_qa_report["status"],
            "final_story_qa_report_path": str(final_story_qa_report_path),
            "render_status": "render_verified",
        })
        subtitle_qa_report_path = job_dir / "subtitle_qa_report.json"
        subtitle_qa_report_path.write_text(
            json.dumps(subtitle_qa_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        final_cinematic_score_report = _write_final_cinematic_score_report(
            job_dir=job_dir,
            job_id=job_id,
            local_vars=locals(),
            script=script,
            audio_results=audio_results,
            subtitles=all_subtitles,
            qa_capabilities=qa_capabilities,
            ruleset=selected_ruleset,
        )

        # ── Complete ──
        result_url = f"/api/jobs/{job_id}/download"
        final_size_mb = final_video.stat().st_size / (1024 * 1024)

        desc, tags = generate_metadata_from_script(script)
        jobs[job_id].update({
            "status": JobStep.COMPLETED,
            "result_url": result_url,
            "download_url": result_url,
            "video_path": str(final_video),
            "final_mp4_path": str(final_video),
            "subtitle_qa_status": subtitle_qa_report.get("sheets_status"),
            "story_continuity_qa_status": story_continuity_qa_report.get("status"),
            "story_continuity_qa_report_path": story_continuity_qa_report.get("story_continuity_qa_report_path"),
            "story_state_trace_path": story_continuity_qa_report.get("story_state_trace_path"),
            "story_state_ledger_path": story_continuity_qa_report.get("story_state_ledger_path"),
            "story_state_timeline_path": story_continuity_qa_report.get("story_state_timeline_path"),
            "image_vision_qa_status": image_vision_qa_report.get("status"),
            "image_vision_qa_report_path": str(image_vision_qa_report_path),
            "render_status": subtitle_qa_report.get("render_status"),
            "subtitle_qa_report_path": str(subtitle_qa_report_path),
            "title": script.title,
            "description": desc,
            "hashtags": tags,
        })

        yield SSEEvent(
            step=JobStep.COMPLETED,
            progress=100.0,
            message=(
                f"🎉 영상 완성! "
                f"({len(scenes)}컷, {total_audio_duration:.0f}초, {final_size_mb:.1f}MB)"
            ),
            result_url=result_url,
            data={
                "job_id": job_id,
                "status": "completed",
                "subtitle_qa_status": jobs[job_id].get("subtitle_qa_status"),
                "story_continuity_qa_status": jobs[job_id].get("story_continuity_qa_status"),
                "story_continuity_qa_report_path": jobs[job_id].get("story_continuity_qa_report_path"),
                "story_state_trace_path": jobs[job_id].get("story_state_trace_path"),
                "story_state_ledger_path": jobs[job_id].get("story_state_ledger_path"),
                "story_state_timeline_path": jobs[job_id].get("story_state_timeline_path"),
                "image_vision_qa_status": jobs[job_id].get("image_vision_qa_status"),
                "image_vision_qa_report_path": jobs[job_id].get("image_vision_qa_report_path"),
                "render_status": jobs[job_id].get("render_status"),
                "download_url": result_url,
                "final_mp4_path": str(final_video),
                "subtitle_qa_report_path": str(subtitle_qa_report_path),
                "error": None,
            },
        )

    except Exception as e:
        logger.exception(f"Pipeline (from JSON) failed for job {job_id}")
        if job_id not in jobs:
            jobs[job_id] = {}
        jobs[job_id].update({
            "status": JobStep.FAILED,
            "subtitle_qa_status": jobs[job_id].get("subtitle_qa_status", "subtitle_qa_failed"),
            "story_continuity_qa_status": jobs[job_id].get("story_continuity_qa_status", "story_continuity_qa_failed"),
            "image_vision_qa_status": jobs[job_id].get("image_vision_qa_status", "image_vision_qa_failed"),
            "render_status": jobs[job_id].get("render_status", "render_failed"),
            "error": str(e),
        })

        yield SSEEvent(
            step=JobStep.FAILED,
            progress=0.0,
            message=f"❌ 오류 발생: {str(e)[:200]}",
            error=str(e),
            data={
                "job_id": job_id,
                "status": "failed",
                "subtitle_qa_status": jobs[job_id].get("subtitle_qa_status"),
                "story_continuity_qa_status": jobs[job_id].get("story_continuity_qa_status"),
                "story_continuity_qa_report_path": jobs[job_id].get("story_continuity_qa_report_path"),
                "story_state_trace_path": jobs[job_id].get("story_state_trace_path"),
                "story_state_ledger_path": jobs[job_id].get("story_state_ledger_path"),
                "story_state_timeline_path": jobs[job_id].get("story_state_timeline_path"),
                "image_vision_qa_status": jobs[job_id].get("image_vision_qa_status"),
                "image_vision_qa_report_path": jobs[job_id].get("image_vision_qa_report_path"),
                "render_status": jobs[job_id].get("render_status"),
                "download_url": None,
                "final_mp4_path": jobs[job_id].get("final_mp4_path") or jobs[job_id].get("video_path"),
                "subtitle_qa_report_path": jobs[job_id].get("subtitle_qa_report_path"),
                "error": str(e),
            },
        )
