"""Story continuity and character state tracking utilities."""
from __future__ import annotations

from copy import deepcopy
import json
import logging
import re
from typing import Any

from app.models import Script

logger = logging.getLogger(__name__)


HAPPY_PRINCE_RULESET = "happy_prince"
GENERIC_RULESET = "generic"


class StoryContinuityError(ValueError):
    """Raised when story continuity QA fails."""

    def __init__(self, issues: list[dict[str, Any]]):
        self.issues = issues
        first = issues[0] if issues else {"reason": "Unknown story continuity failure"}
        super().__init__(f"Story Continuity QA Failed: {first.get('reason', 'Unknown story continuity failure')}")


HAPPY_PRINCE_INITIAL_STATE: dict[str, Any] = {
    "prince": {
        "ruby": True,
        "left_sapphire": True,
        "right_sapphire": True,
        "gold_leaf_percent": 100,
        "lead_heart": True,
        "lead_exposed": False,
        "beauty_level": 100,
        "is_statue": True,
    },
    "swallow": {
        "alive": True,
        "is_living_bird": True,
        "blue_feathers": True,
        "white_chest": True,
        "emotion": "loyal",
        "forbidden_materials": ["golden", "metallic", "statue", "bronze", "stone"],
    },
    "character_state": {
        "prince": {"is_statue": True, "beauty_level": 100, "beauty_loss_degree": 0, "emotion": "sorrowful"},
        "swallow": {"alive": True, "is_living_bird": True, "blue_feathers": True, "white_chest": True, "life_force": 100, "emotion": "loyal"},
    },
    "asset_state": {
        "ruby": {"present": True, "attached_to": "prince_statue", "attached_to_prince": True, "current_holder": "prince_statue", "origin_holder": "prince_statue", "transfer_event": None, "delivery_event": None, "history": []},
        "left_sapphire": {"present": True, "attached_to": "prince_left_eye", "attached_to_prince": True, "current_holder": "prince_statue", "origin_holder": "prince_left_eye", "transfer_event": None, "delivery_event": None, "history": []},
        "right_sapphire": {"present": True, "attached_to": "prince_right_eye", "attached_to_prince": True, "current_holder": "prince_statue", "origin_holder": "prince_right_eye", "transfer_event": None, "delivery_event": None, "history": []},
        "gold_leaf": {"present": True, "attached_to": "prince_statue", "attached_to_prince": True, "current_holder": "prince_statue", "origin_holder": "prince_statue", "transfer_event": None, "delivery_event": None, "on_prince_percent": 100, "history": []},
        "lead_heart": {"present": True, "attached_to": "prince_statue", "current_holder": "prince_statue", "history": []},
    },
    "event_state": {"events_seen": [], "last_event_by_asset": {}},
    "emotion_state": {"prince": "sorrowful", "swallow": "loyal"},
    "relationship_state": {
        "prince_swallow": {
            "from_character": "prince",
            "to_character": "swallow",
            "relation_type": "companion",
            "met": False,
            "trust_level": 0,
            "loyalty_level": 0,
            "conflict_level": 0,
            "affection_level": 0,
            "commitment": "none",
            "bond": "strangers",
            "swallow_committed_to_prince": False,
            "relationship_phase": "strangers",
            "history": [],
        }
    },
    "memory_state": {},
    "consequence_state": {},
    "theme_state": {"sacrifice": 0, "compassion": 0, "charity": 0, "love": 0, "redemption": 0},
    "symbol_state": {"lead_heart": "hidden_goodness", "sacrifice_degree": 0, "prince_beauty": "radiant", "swallow_life_force": 100, "relationship_phase": "strangers"},
    "character_arc_state": {"prince_arc": ["beautiful"], "swallow_arc": ["wandering"]},
    "callback_state": {},
    "objects": {},
}

REMOVAL_VERBS = (
    "주", "주었", "줬", "나누", "나누기로", "건네", "맡기", "맡겼", "떼", "떼어", "뽑", "빼", "빼냈", "제거", "사라", "잃", "기부", "가져갔", "가져갔다", "희생", "희생했", "희생하기", "바치", "내어주", "내어줬", "보내", "보냈", "옮겼",
    "give", "gave", "given", "entrust", "entrusted", "donate", "donated", "remove", "removed", "detach", "detached", "take", "took", "taken", "plucked", "lost", "gone",
)

SPIRITUAL_MARKERS = ("천국", "하늘", "영혼", "신", "하느님", "천사", "heaven", "soul", "spirit", "angel", "god")


FORBIDDEN_PRESENT_PATTERNS = {
    "ruby": ("ruby", "루비", "붉은 보석", "red jewel"),
    "sapphire": ("sapphire", "사파이어", "blue jewel", "푸른 보석"),
    "full_gold": (
        "fully golden", "complete gold", "entirely gold", "perfect gold", "intact gold",
        "완전한 황금", "온전한 황금", "화려한 황금", "황금빛으로 빛나는",
    ),
    "alive_swallow": ("living swallow", "alive swallow", "살아있는 제비", "날아", "flying swallow"),
}

ABSENCE_MARKERS = (
    "no ", "without", "missing", "absent", "empty", "gone", "removed", "lost", "dull",
    "not attached", "not visible", "detached", "carried away", "taken away",
    "없", "없는", "사라", "비어", "잃", "빠진", "제거", "남아있지", "초라",
    "분리", "떼", "떨어", "빠져", "옮겼", "가져가",
)

GENERIC_OBJECTS = {
    "apples": ("apple", "apples", "사과", "열매", "fruit", "fruits"),
    "branches": ("branch", "branches", "가지"),
    "leaves": ("leaf", "leaves", "잎"),
    "trunk": ("trunk", "줄기", "몸통"),
    "sword": ("sword", "blade", "검", "칼"),
    "crown": ("crown", "왕관"),
    "letter": ("letter", "note", "편지"),
    "key": ("key", "열쇠"),
    "ring": ("ring", "반지"),
    "cross": ("cross", "crucifix", "십자가"),
    "book": ("book", "책"),
    "staff": ("staff", "wand", "cane", "지팡이"),
}

# Continuity QA is LLM-first (Option A): the keyword heuristics below only
# produce non-binding *candidate hints*. The real verdict comes from an LLM that
# reads the whole story (build_story_continuity_qa_report_async), so it catches
# breaks the heuristic misses (false negatives) and ignores the false positives it
# raises. The judge fails OPEN — if the LLM is unreachable it degrades to the raw
# heuristic verdict, so a genuine break the heuristic *did* catch is still
# surfaced, and LLM downtime never kills a job. See judge_continuity_issues_async.

APPEAR_MARKERS = ("appeared", "appears", "found", "held", "carried", "등장", "나타", "들고", "쥐고", "보이")
TRANSFER_MARKERS = ("give", "gave", "hand", "handed", "pass", "passed", "deliver", "delivered", "carry", "carried", "건네", "전해", "전달", "주었", "줬", "나누")
RESTORE_MARKERS = ("restore", "restored", "returned", "back", "again", "복원", "되돌", "다시", "돌아")
DUPLICATE_MARKERS = ("two", "both", "duplicate", "copy", "copies", "둘", "두 개", "복제", "여러")
TIME_MARKERS = {"night": ("night", "midnight", "moon", "밤", "한밤"), "day": ("day", "daylight", "sunny", "낮", "햇살"), "dawn": ("dawn", "sunrise", "새벽"), "sunset": ("sunset", "dusk", "황혼", "저녁")}
WEATHER_MARKERS = {"snow": ("snow", "snowy", "snowstorm", "눈보라", "눈송이", "폭설", "눈 내"), "rain": ("rain", "rainy", "rainstorm", "raindrop", "빗방울", "빗속", "비 내", "폭우"), "fog": ("fog", "mist", "안개"), "clear": ("clear sky", "clear weather", "맑", "별빛")}
LOCATION_MARKERS = {"city_square": ("square", "plaza", "광장"), "street": ("street", "alley", "거리", "골목"), "room": ("room", "bedroom", "방"), "rooftop": ("roof", "rooftop", "지붕"), "church": ("church", "cathedral", "교회", "성당"), "heaven": ("heaven", "sky kingdom", "천국", "하늘")}
CAMERA_MARKERS = {"close_up": ("close-up", "closeup", "클로즈업"), "wide": ("wide shot", "long shot", "전경", "와이드"), "left_to_right": ("left to right", "왼쪽에서 오른쪽"), "right_to_left": ("right to left", "오른쪽에서 왼쪽"), "overhead": ("overhead", "top-down", "위에서")}


def _strip_markdown(text: str) -> str:
    return str(text or "").replace("**", "")


def _norm(text: str) -> str:
    return _strip_markdown(text).lower()


def _scene_text(scene: Any) -> str:
    return " ".join([
        getattr(scene, "narration", "") or "",
        getattr(scene, "image_prompt", "") or "",
    ])


def _extract_visual_state(image_prompt: str) -> str:
    # Tolerate nested single-level [...] groups inside the tag.
    match = re.search(r"\[VISUAL_STATE:\s*((?:[^\[\]]|\[[^\[\]]*\])*)\]", image_prompt or "", re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else ""


def _has_any(text: str, markers: tuple[str, ...] | list[str]) -> bool:
    lower = _norm(text)
    return any(marker.lower() in lower for marker in markers)


def _has_removal_context(text: str) -> bool:
    return _has_any(text, REMOVAL_VERBS)


def _mentions_present(text: str, markers: tuple[str, ...]) -> bool:
    lower = _norm(text)
    if not any(marker.lower() in lower for marker in markers):
        return False
    window = lower
    if any(absence in window for absence in ABSENCE_MARKERS):
        return False
    return True


_RUBY_ALLOWED_TRANSFER_CONTEXTS = (
    "ruby with recipient",
    "recipient holding ruby",
    "recipient holding a ruby",
    "seamstress holding ruby",
    "seamstress holding a ruby",
    "child receiving ruby",
    "child receives ruby",
    "swallow carrying ruby",
    "swallow carrying a ruby",
    "swallow carrying red ruby",
    "swallow delivering ruby",
    "ruby delivered",
    "ruby delivered to poor family",
    "ruby with the recipient",
    "ruby no longer attached to prince",
    "ruby no longer attached to the prince",
    "ruby not attached to prince",
    "ruby is not attached to prince",
    "ruby detached",
    "detached ruby",
    "가난한 집에 루비",
    "가난한 가정에 루비",
    "재봉사에게 루비",
    "아이에게 루비",
    "루비를 전했습니다",
    "루비를 전달",
    "루비를 건넸",
    "루비를 가져",
    "루비를 들고",
    "루비를 물고",
    "제비는 루비",
    "제비가 루비",
    "재봉사가 루비",
    "아이가 루비",
)

_RUBY_PRINCE_REAPPEARANCE_PATTERNS = (
    r"\bruby\s+(?:is\s+)?(?:attached|restored|returned)\s+(?:to|on)\s+(?:the\s+)?(?:prince|statue|sword|hilt|sword\s+hilt)",
    r"\bruby\s+(?:is\s+)?(?:on|in|at)\s+(?:the\s+)?(?:prince(?:'s)?(?:\s+statue|\s+sword|\s+hilt|\s+sword\s+hilt|\s+chest|\s+body|\s+crown)?|statue|sword|hilt|sword\s+hilt|chest|body|crown)",
    r"\b(?:prince|statue)\s+(?:has|wearing|bearing|holding)\s+(?:a\s+)?(?:bright\s+|shining\s+|red\s+)?ruby",
    r"\b(?:prince|statue)\s+with\s+(?:a\s+)?(?:bright\s+|shining\s+|red\s+)?ruby",
    r"\b(?:sword|hilt|sword\s+hilt|chest|body|crown)\s+(?:has|with|bearing|holding)\s+(?:a\s+)?(?:bright\s+|shining\s+|red\s+)?ruby",
    r"왕자[^.?!\n]*(?:검|손잡이|몸|가슴|동상|왕관)?[^.?!\n]*루비[^.?!\n]*(?:붙|달려|빛|돌아|다시)",
    r"(?:검|칼|손잡이|동상|가슴|몸|왕관)(?:에|에는|에서|의| 위에)[^.?!\n]*루비",
    r"(?:검|칼|손잡이|동상|가슴|몸|왕관)[^.?!\n]*루비[^.?!\n]*(?:붙|달려|빛|돌아|다시)",
    r"루비(?:가|는)?[^.?!\n]*(?:왕자|동상|검|칼|손잡이|가슴|몸|왕관)(?:에|에게|위에)[^.?!\n]*(?:붙|달려|빛|돌아|다시|있)",
)

_RUBY_PRINCE_NEGATIVE_CONTEXTS = (
    "no ruby on prince",
    "no ruby on the prince",
    "no ruby on prince/sword",
    "no ruby on the prince statue",
    "no ruby on the sword",
    "no ruby on sword",
    "no ruby on hilt",
    "no ruby on the hilt",
    "not attached to prince",
    "not attached to the prince",
    "must not reappear",
    "do not show a ruby still attached",
    "ruby_attached=false",
    "ruby absent",
    "ruby not attached",
    "ruby not present",
    "ruby is not attached",
    "ruby no longer attached",
    "ruby detached",
    "detached ruby",
    "ruby removed",
    "empty ruby socket",
    "no ruby",
    "ruby not on",
    "루비가 없는",
    "루비 없음",
    "루비가 붙어 있지",
    "루비가 붙지",
    "ruby not present",
)


def _ruby_reappeared_on_prince(text: str) -> bool:
    """Return True only when a removed ruby is shown restored to the prince/statue/sword."""
    lower = _norm(text)
    if not _has_any(lower, ("ruby", "루비", "red jewel", "붉은 보석")):
        return False
    if _has_any(lower, _RUBY_PRINCE_NEGATIVE_CONTEXTS):
        return False
    for pattern in _RUBY_PRINCE_REAPPEARANCE_PATTERNS:
        if re.search(pattern, lower):
            return True
    if _has_any(lower, _RUBY_ALLOWED_TRANSFER_CONTEXTS):
        return False
    return False


def _is_spiritual_scene(text: str) -> bool:
    return _has_any(text, SPIRITUAL_MARKERS)


def _is_non_event_narration_scene(scene_context: dict[str, Any] | None) -> bool:
    if not isinstance(scene_context, dict):
        return False
    beat_type = str(scene_context.get("beat_type") or "").strip().lower()
    scene_role = str(scene_context.get("scene_role") or "").strip().lower()
    event = str(scene_context.get("event") or "").strip().lower()
    return beat_type == "hook" or scene_role == "visual_lingering" or event == "opening_hook"


def _scene_context_map(story_blueprint: dict[str, Any] | None) -> dict[int, dict[str, Any]]:
    if not isinstance(story_blueprint, dict):
        return {}
    contexts: dict[int, dict[str, Any]] = {}
    for beat in story_blueprint.get("beats", []) or []:
        if not isinstance(beat, dict):
            continue
        try:
            scene_number = int(beat.get("scene") or beat.get("scene_number") or 0)
        except (TypeError, ValueError):
            continue
        if scene_number <= 0:
            continue
        scene_contract = beat.get("scene_contract") or {}
        contexts[scene_number] = {
            "beat_type": beat.get("beat_type"),
            "scene_role": beat.get("scene_role"),
            "event": beat.get("event"),
            "parent_beat_id": beat.get("parent_beat_id"),
            "asset_state_after": scene_contract.get("asset_state_after") or {},
            "asset_transitions": scene_contract.get("asset_transitions") or [],
        }
    return contexts


def detect_story_ruleset(topic: str, script: Script) -> str | None:
    joined = " ".join([
        topic or "",
        script.title or "",
        script.character_sheet or "",
        " ".join(_scene_text(scene) for scene in script.scenes),
    ])
    compact = joined.replace(" ", "").lower()
    if any(marker in compact for marker in ("행복한왕자", "happyprince")):
        return HAPPY_PRINCE_RULESET
    return GENERIC_RULESET


def _empty_generic_state() -> dict[str, Any]:
    return {"character_state": {}, "asset_state": {}, "event_state": {}, "emotion_state": {}, "relationship_state": {}, "memory_state": {}, "consequence_state": {}, "theme_state": {}, "symbol_state": {}, "character_arc_state": {}, "callback_state": {}, "objects": {}, "characters": {}}


def _initial_state(ruleset: str | None, story_structure: Any | None = None) -> dict[str, Any]:
    if ruleset == HAPPY_PRINCE_RULESET:
        return deepcopy(HAPPY_PRINCE_INITIAL_STATE)
    state = _empty_generic_state()
    if story_structure is not None:
        # Seed asset/character state from the LLM-extracted structure so the ledger
        # tracks the story's real objects and people (rickshaw, kim_cheom_ji).
        for asset in getattr(story_structure, "assets", []) or []:
            holder = asset.initial_holder or "scene"
            state["asset_state"][asset.id] = {
                "present": True,
                "current_holder": holder,
                "origin_holder": holder,
                "display_name": asset.display_name,
                "history": [],
            }
        for character in getattr(story_structure, "characters", []) or []:
            state["character_state"][character.id] = {
                "present": True,
                "alive": True,
                "can_die": bool(character.can_die),
                "role": character.role,
                "display_name": character.display_name,
            }
    return state


def _event(event_type: str, scene_number: int, source_text: str, state_delta: dict[str, Any], confidence: float = 0.95) -> dict[str, Any]:
    return {
        "type": event_type,
        "scene_number": scene_number,
        "confidence": confidence,
        "source_text": _strip_markdown(source_text).strip(),
        "state_delta": state_delta,
    }


def _blueprint_events_from_context(scene_context: dict[str, Any] | None, scene_number: int) -> list[dict[str, Any]]:
    """Turn the blueprint beat's own event into canonical scene events.

    The blueprint is the single source of truth: the duration engine already assigned
    each scene its event (e.g. shim_cheong_jumps_into_indangsu). We surface that event
    verbatim rather than re-deriving it from narration text.

    Accepts a str (current schema) or a list of strings (future multi-event beats),
    preserving order. Beats without an event yield an empty list.
    """
    if not isinstance(scene_context, dict):
        return []
    raw = scene_context.get("event")
    if raw is None:
        return []
    values = raw if isinstance(raw, (list, tuple)) else [raw]
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in values:
        event_type = str(value or "").strip()
        if not event_type or event_type in seen:
            continue
        seen.add(event_type)
        events.append({
            "type": event_type,
            "scene_number": scene_number,
            "confidence": 1.0,
            "source": "blueprint",
        })
    return events


def extract_story_events(scene: Any, ruleset: str, state_before: dict[str, Any] | None = None, scene_context: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Extract canonical story events from narration/image metadata before state updates."""
    if ruleset != HAPPY_PRINCE_RULESET:
        # Generic event collection layer:
        #   blueprint events (source of truth)  ->  object detection  ->  merge  ->  dedupe
        scene_number = int(getattr(scene, "scene_number", 0) or 0)
        merged: list[dict[str, Any]] = _blueprint_events_from_context(scene_context, scene_number)
        seen_types = {str(event.get("type")) for event in merged if event.get("type")}
        for event in _detect_generic_events(scene, state_before or {}, scene_context=scene_context):
            event_type = str(event.get("type") or "")
            # Skip object-detection events that duplicate a blueprint event; keep
            # non-typed state-delta entries (e.g. {"type": "set", ...}) as-is.
            if event_type and event_type in seen_types:
                continue
            if event_type:
                seen_types.add(event_type)
            merged.append(event)
        return merged

    narration = getattr(scene, "narration", "") or ""
    image_prompt = getattr(scene, "image_prompt", "") or ""
    visual_state = _extract_visual_state(image_prompt)
    source_text = " ".join([narration, visual_state])
    narration_lower = _norm(narration)
    visual_lower = _norm(visual_state)
    lower = _norm(source_text)
    scene_number = int(getattr(scene, "scene_number", 0) or 0)
    suppress_narration_asset_events = _is_non_event_narration_scene(scene_context)
    state_before = state_before or deepcopy(HAPPY_PRINCE_INITIAL_STATE)
    events: list[dict[str, Any]] = []

    allow_gold_leaf_removal = True
    if isinstance(scene_context, dict):
        bp_event = scene_context.get("event")
        bp_beat_type = scene_context.get("beat_type")
        if bp_event not in ("remove_gold_leaf", "deliver_gold_leaf") and bp_beat_type != "asset_transfer":
            allow_gold_leaf_removal = False

    removal_in_narration = _has_removal_context(narration)
    removal_in_visual_state = _has_removal_context(visual_state)
    absent_in_visual_state = _has_any(visual_state, ABSENCE_MARKERS)
    event_source_text = narration if removal_in_narration else (visual_state if (removal_in_visual_state or absent_in_visual_state) else "")
    event_lower = _norm(event_source_text)
    ruby_source_text = " ".join(part for part in (narration, image_prompt, visual_state) if part)
    ruby_visual_change = _has_any(visual_state, ("ruby detached", "ruby removed", "missing ruby", "no ruby", "empty ruby", "루비 분리", "루비 제거", "루비 없음", "루비 없는", "루비가 없는"))
    ruby_transfer_intent = _has_any(ruby_source_text, ("removing the large red ruby", "removing the red ruby", "ruby from the sword hilt", "swallow carrying red ruby", "swallow carrying the red ruby", "detached red ruby", "루비를 제비에게", "루비를 쥐고", "루비를 물고"))

    scene_one_explicit_visual_change = scene_number == 1 and (removal_in_visual_state or absent_in_visual_state)
    ruby_still_on_prince_before = state_before.get("prince", {}).get("ruby") is not False
    if ruby_still_on_prince_before and (not suppress_narration_asset_events or ruby_visual_change or ruby_transfer_intent) and (scene_number > 1 or scene_one_explicit_visual_change) and _has_any(ruby_source_text, ("ruby", "루비", "붉은 보석", "붉은보석", "red jewel")) and (_has_removal_context(ruby_source_text) or ruby_visual_change or ruby_transfer_intent):
        events.append(_event("remove_ruby", scene_number, ruby_source_text, {"ruby": False}))

    sapphire_source_text = " ".join([narration, image_prompt, visual_state])
    sapphire_lower = _norm(sapphire_source_text)
    sapphire_mentioned = _has_any(sapphire_source_text, ("sapphire", "사파이어", "blue jewel", "푸른 보석", "blue sapphire"))
    sapphire_transfer_markers = (
        "sapphire removed", "sapphire detached", "detached blue sapphire", "carrying detached blue sapphire", "carrying final detached blue sapphire",
        "left sapphire removed", "left sapphire detached", "left_sapphire_attached=false",
        "right sapphire removed", "right sapphire detached", "right_sapphire_attached=false",
        "final sapphire", "second sapphire", "final detached blue sapphire", "right-side hollow", "newly emptied right",
        "one sapphire eye removed", "one empty left sapphire eye socket", "empty left sapphire eye socket", "empty right sapphire eye socket", "both eye sockets empty", "both sapphire eyes gone", "fully blind",
        "사파이어를 떼", "사파이어를 빼", "사파이어를 제비", "사파이어 눈을", "한쪽 사파이어", "왼쪽 사파이어", "오른쪽 사파이어", "사파이어 눈도", "오른쪽 눈", "아무것도 보이지",
    )
    sapphire_absence_only_markers = (
        "sapphire not present", "left sapphire not present", "right sapphire not present", "no sapphire eyes", "sapphire absent",
        "left sapphire present, attached to prince false", "right sapphire present, attached to prince false",
        "current holder swallow", "current_holder=swallow", "current_holder swallow",
    )
    sapphire_explicit_change = _has_any(sapphire_source_text, sapphire_transfer_markers)
    sapphire_explicit_present_only = _has_any(sapphire_source_text, ("sapphire eyes present", "sapphire eyes intact", "shining blue sapphire eyes", "sapphire eye still shining", "sapphire eyes/details are present")) and not sapphire_explicit_change
    sapphire_absence_only = _has_any(sapphire_source_text, sapphire_absence_only_markers) and not sapphire_explicit_change
    eye_donation = bool(sapphire_source_text) and not sapphire_absence_only and not sapphire_explicit_present_only and sapphire_explicit_change and ("눈" in sapphire_lower or "eye" in sapphire_lower or "eyes" in sapphire_lower or "sapphire" in sapphire_lower or "사파이어" in sapphire_lower)

    # FIX 1 & 3: Sapphire extraction is ONLY for Scenes 3-5, NEVER for Scene 6+.
    # Scene 6+ must still continue through gold_leaf, lead_heart, death, and
    # heavenly-resolution extraction below.
    if not suppress_narration_asset_events and scene_number < 6 and (scene_number > 1 or (scene_number == 1 and (removal_in_visual_state or absent_in_visual_state))) and not sapphire_absence_only and not sapphire_explicit_present_only and (sapphire_mentioned or eye_donation):
        if sapphire_explicit_change or eye_donation:
            left_marked = any(marker in sapphire_lower for marker in ("left", "left_sapphire", "왼", "왼쪽", "왼 눈", "first", "첫 번째", "첫번째", "첫째"))
            right_marked = any(marker in sapphire_lower for marker in ("right", "right_sapphire", "오른", "오른쪽", "오른 눈", "second", "두 번째", "두번째", "둘째", "final sapphire", "fully blind", "both eye sockets empty", "both sapphire eyes", "아무것도 보이지"))
            left_available = state_before.get("prince", {}).get("left_sapphire", True) is not False
            right_available = state_before.get("prince", {}).get("right_sapphire", True) is not False

            # FIX 3: Deterministic scene-to-event mapping
            # Scene 4 = left sapphire, Scene 5 = right sapphire (deterministic override)
            if scene_number == 4 and left_available:
                events.append(_event("remove_left_sapphire", scene_number, sapphire_source_text, {"left_sapphire": False}))
            elif scene_number == 5 and right_available:
                events.append(_event("remove_right_sapphire", scene_number, sapphire_source_text, {"right_sapphire": False}))
            # Fallback for other scenes based on explicit markers
            elif right_marked and right_available and (not left_marked or not left_available):
                events.append(_event("remove_right_sapphire", scene_number, sapphire_source_text, {"right_sapphire": False}))
            elif left_marked and left_available:
                events.append(_event("remove_left_sapphire", scene_number, sapphire_source_text, {"left_sapphire": False}))
            elif right_marked and right_available:
                events.append(_event("remove_right_sapphire", scene_number, sapphire_source_text, {"right_sapphire": False}))
            elif left_available:
                events.append(_event("remove_sapphire_sequence", scene_number, sapphire_source_text, {"left_sapphire": False}))
            elif right_available:
                events.append(_event("remove_sapphire_sequence", scene_number, sapphire_source_text, {"right_sapphire": False}))

    swallow_death_or_farewell = _has_any(source_text, (
        "제비는 죽", "제비가 죽", "죽었", "죽었습니다", "swallow died", "dead swallow", "lifeless swallow", "최후", "숨을 거두", "죽고",
        "잠들었", "영원한 안식", "발치에 잠들", "안식을 찾", "생을 마쳤", "이별", "마감",
    )) and _has_any(source_text, ("제비", "swallow"))

    if swallow_death_or_farewell:
        events.append(_event("swallow_dies", scene_number, source_text, {"swallow_alive": False}))

    current_gold_leaf_value = _get_path(state_before, "prince.gold_leaf_percent")
    current_gold_leaf = int(current_gold_leaf_value if current_gold_leaf_value is not None else 100)
    gold_leaf_zero_markers = (
        "no gold leaf remaining",
        "gold leaf 0 percent",
        "gold leaf 0%",
        "0 percent gold leaf",
        "0% gold leaf",
        "no gold leaf",
        "gold leaf completely gone",
        "gold leaf is completely gone",
        "gold leaf gone",
        "gold leaf absent",
        "금박이 모두 사라",
        "금박 모두 사라",
        "금박이 남아 있지",
        "금박이 남아있지",
        "금박 없음",
        "금박 0",
    )
    gold_leaf_result_context = _has_any(source_text, ("lead heart", "납 심장", "심장", "evidence", "증거")) and not _has_any(event_source_text, ("내어주", "주었", "줬", "나누", "떼", "removed", "remove", "give", "gave", "given"))
    gold_leaf_zero_in_visual_state = _has_any(visual_state, gold_leaf_zero_markers)
    gold_leaf_zero_in_narration = _has_any(narration, gold_leaf_zero_markers)
    if allow_gold_leaf_removal and not swallow_death_or_farewell and current_gold_leaf > 0 and (gold_leaf_zero_in_visual_state or (not suppress_narration_asset_events and gold_leaf_zero_in_narration)):
        event_text = visual_state if gold_leaf_zero_in_visual_state else source_text
        percent_match = re.search(r"(\d{1,3})\s*%\s*gold leaf remains on prince", event_text.lower())
        target_gold_leaf = max(0, min(100, int(percent_match.group(1)))) if percent_match else 0
        events.append(_event("remove_gold_leaf", scene_number, event_text, {"gold_leaf_delta": target_gold_leaf - current_gold_leaf, "prince_beauty_level_delta": -40}))
    elif allow_gold_leaf_removal and not suppress_narration_asset_events and not swallow_death_or_farewell and current_gold_leaf > 0 and not gold_leaf_result_context and event_source_text and _has_removal_context(event_source_text) and _has_any(event_source_text, ("gold leaf", "gold leaves", "gold plating", "gold piece", "gold pieces", "황금잎", "금박", "황금 조각", "황금조각", "금 조각", "금조각", "겉의 금", "황금", "금이", "gold", "장식")):
        events.append(_event("remove_gold_leaf", scene_number, event_source_text, {"gold_leaf_delta": -30, "prince_beauty_level_delta": -20}))
    elif allow_gold_leaf_removal and not swallow_death_or_farewell and current_gold_leaf > 0 and _has_any(visual_state, ("almost no gold", "no gold", "barely any gold", "거의 금", "금도 모두 사라", "금박 없음")):
        events.append(_event("remove_gold_leaf", scene_number, visual_state, {"gold_leaf_delta": -60, "prince_beauty_level_delta": -40}))

    ruby_delivery_negative = _has_any(source_text, ("ruby absent", "ruby not present", "no ruby", "no ruby remains", "ruby removed", "ruby detached", "empty ruby socket"))
    ruby_delivery_positive = _has_any(source_text, ("ruby delivered", "ruby visible", "ruby with recipient", "ruby in", "ruby to", "루비를 전", "루비를 가져", "루비를 건네"))
    if not suppress_narration_asset_events and not ruby_delivery_negative and ruby_delivery_positive and _has_any(source_text, ("ruby", "루비")) and _has_any(source_text, ("poor woman", "poor family", "poor house", "가난한 집", "가난한 여인", "재봉사", "가난한 사람")):
        events.append(_event("deliver_ruby", scene_number, source_text, {"deliver_asset": "ruby", "current_holder": "poor_woman"}, confidence=0.85))
    if not suppress_narration_asset_events and _has_any(source_text, ("sapphire", "사파이어")) and _has_any(source_text, ("student", "writer", "학생", "작가")):
        events.append(_event("deliver_left_sapphire", scene_number, source_text, {"deliver_asset": "left_sapphire", "current_holder": "student"}, confidence=0.85))
    if not suppress_narration_asset_events and _has_any(source_text, ("sapphire", "사파이어")) and _has_any(source_text, ("match girl", "match-girl", "성냥팔이", "소녀")):
        events.append(_event("deliver_right_sapphire", scene_number, source_text, {"deliver_asset": "right_sapphire", "current_holder": "match_girl"}, confidence=0.85))
    if not suppress_narration_asset_events and _has_any(source_text, ("gold", "gold leaf", "황금", "금박", "황금 조각")) and _has_any(source_text, ("poor people", "poor", "가난한 사람", "가난한 이")):
        events.append(_event("deliver_gold_leaf", scene_number, source_text, {"deliver_asset": "gold_leaf", "current_holder": "poor_people"}, confidence=0.85))

    lead_exposure_markers = ("lead exposed", "exposed lead", "dull lead", "gray lead", "grey lead", "bare lead", "stripped lead", "납이 드러", "납으로 드러", "초라", "shabby", "bare", "stripped", "녹여", "melted", "dull")
    if _has_any(source_text, lead_exposure_markers):
        events.append(_event("expose_lead", scene_number, source_text, {"lead_exposed": True, "prince_beauty_level_delta": -20}))

    if _has_any(source_text, ("lead heart", "납 심장", "심장")) and _has_any(source_text, ("남", "remain", "remained", "left")):
        events.append(_event("lead_heart_remains", scene_number, source_text, {"lead_heart": True}))

    # Death/farewell is handled before gold-leaf absence so Scene 8 does not become another removal event.

    if _is_spiritual_scene(source_text):
        events.append(_event("heavenly_resolution", scene_number, source_text, {"heavenly_resolution": True}, confidence=0.9))

    swallow_alive = _get_path(state_before, "swallow.alive")
    if swallow_alive is None:
        swallow_alive = True

    if swallow_alive:
        if _has_any(source_text, ("처음 만", "처음만", "만났", "first met", "met for the first time", "encountered", "came to the prince")):
            events.append(_event("relationship_met", scene_number, source_text, {"relationship_stage": "met"}, confidence=0.85))
        if _has_any(source_text, ("도와", "부탁", "전했", "전했습니다", "carried", "help", "helped", "request", "errand")):
            events.append(_event("relationship_helping", scene_number, source_text, {"relationship_stage": "helper"}, confidence=0.8))
        if _has_any(source_text, ("곁에 머물", "떠나지", "함께 있", "stay with", "stayed beside", "remain with", "would not leave")):
            events.append(_event("relationship_committed", scene_number, source_text, {"relationship_stage": "committed"}, confidence=0.85))
        existing_event_types = {event.get("type") for event in events if isinstance(event, dict)}
        if not ({"swallow_dies", "heavenly_resolution"} & existing_event_types) and _has_any(source_text, ("사랑", "충성", "희생", "죽", "loved", "loyal", "devoted", "sacrifice", "died")) and _has_any(source_text, ("왕자", "prince")):
            events.append(_event("relationship_sacrificial_love", scene_number, source_text, {"relationship_stage": "sacrificial_love"}, confidence=0.8))

    return events


def _detect_generic_events(scene: Any, state_before: dict[str, Any], scene_context: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    text = " ".join([getattr(scene, "narration", "") or "", _extract_visual_state(getattr(scene, "image_prompt", "") or "")])
    lower = _norm(text)
    scene_number = int(getattr(scene, "scene_number", 0) or 0)
    suppress_narration_asset_events = _is_non_event_narration_scene(scene_context)
    events: list[dict[str, Any]] = []
    removal = _has_removal_context(text) or any(marker in lower for marker in ("no ", "없", "없는", "사라", "only a stump"))
    transfer = _has_any(text, TRANSFER_MARKERS)
    restore = _has_any(text, RESTORE_MARKERS)
    duplicate = _has_any(text, DUPLICATE_MARKERS)
    appear = _has_any(text, APPEAR_MARKERS)
    for key, aliases in GENERIC_OBJECTS.items():
        if not any(alias.lower() in lower for alias in aliases):
            continue
        if duplicate:
            events.append(_event("object_duplicate", scene_number, text, {"object_id": key, "count": 2}, confidence=0.75))
        elif restore:
            events.append(_event("object_restore", scene_number, text, {"object_id": key, "present": True}, confidence=0.8))
        elif transfer and not suppress_narration_asset_events:
            events.append(_event("object_transfer", scene_number, text, {"object_id": key, "present": True, "current_holder": "transferred"}, confidence=0.8))
        elif removal and not suppress_narration_asset_events:
            events.append(_event("object_remove", scene_number, text, {"object_id": key, "present": False}, confidence=0.8))
            events.append({"type": "set", "entity": f"objects.{key}.present", "value": False, "reason": f"generic_{key}_removed"})
        elif appear:
            events.append(_event("object_appear", scene_number, text, {"object_id": key, "present": True}, confidence=0.7))
    if any(marker in lower for marker in ("died", "dead", "죽", "사망", "숨을 거두")):
        events.append({"type": "note", "entity": "characters.death", "reason": "generic_death_event"})
    return events


def _get_path(state: dict[str, Any], path: str) -> Any:
    current: Any = state
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _set_path(state: dict[str, Any], path: str, value: Any) -> None:
    current = state
    parts = path.split(".")
    for part in parts[:-1]:
        current = current.setdefault(part, {})
    current[parts[-1]] = value


def _append_asset_history(state: dict[str, Any], asset_id: str, event: dict[str, Any], from_holder: str | None, to_holder: str | None) -> None:
    asset = state.setdefault("asset_state", {}).setdefault(asset_id, {})
    history = asset.setdefault("history", [])
    history.append({
        "scene_number": event.get("scene_number"),
        "event": event.get("type"),
        "from": from_holder,
        "to": to_holder,
    })
    event_state = state.setdefault("event_state", {})
    event_state.setdefault("events_seen", []).append(event.get("type"))
    event_state.setdefault("last_event_by_asset", {})[asset_id] = event.get("type")


def _transfer_asset(state: dict[str, Any], asset_id: str, event: dict[str, Any], to_holder: str, attached_to: str | None = None) -> None:
    asset = state.setdefault("asset_state", {}).setdefault(asset_id, {})
    from_holder = asset.get("current_holder")
    asset["present"] = True
    asset["attached_to"] = attached_to
    asset["attached_to_prince"] = attached_to in ("prince_statue", "prince_left_eye", "prince_right_eye")
    asset["current_holder"] = to_holder
    asset.setdefault("origin_holder", from_holder or "prince_statue")
    asset["transfer_event"] = event.get("type")
    _append_asset_history(state, asset_id, event, from_holder, to_holder)


def _deliver_asset(state: dict[str, Any], asset_id: str, event: dict[str, Any], to_holder: str) -> None:
    asset = state.setdefault("asset_state", {}).setdefault(asset_id, {})
    from_holder = asset.get("current_holder")
    asset["current_holder"] = to_holder
    asset["attached_to"] = None
    asset["attached_to_prince"] = False
    asset["delivery_event"] = event.get("type")
    _append_asset_history(state, asset_id, event, from_holder, to_holder)


def _object_entry(state: dict[str, Any], object_id: str) -> dict[str, Any]:
    objects = state.setdefault("objects", {})
    entry = objects.setdefault(object_id, {})
    entry.setdefault("present", True)
    entry.setdefault("count", 1)
    entry.setdefault("canonical_owner", None)
    entry.setdefault("current_holder", None)
    entry.setdefault("attached_to", None)
    entry.setdefault("location", None)
    entry.setdefault("unique", True)
    entry.setdefault("last_event", "init")
    entry.setdefault("history", [])
    return entry


def _record_object_event(state: dict[str, Any], object_id: str, event: dict[str, Any], *, present: bool | None = None, count: int | None = None, holder: str | None = None, attached_to: str | None = None, location: str | None = None) -> None:
    entry = _object_entry(state, object_id)
    before = {"present": entry.get("present"), "count": entry.get("count"), "current_holder": entry.get("current_holder"), "attached_to": entry.get("attached_to"), "location": entry.get("location")}
    if present is not None:
        entry["present"] = bool(present)
    if count is not None:
        entry["count"] = max(0, int(count))
    if holder is not None:
        entry["current_holder"] = holder
    if attached_to is not None or present is False:
        entry["attached_to"] = attached_to
    if location is not None:
        entry["location"] = location
    entry["last_event"] = event.get("type")
    entry.setdefault("history", []).append({"scene_number": event.get("scene_number"), "event": event.get("type"), "from": before, "to": {"present": entry.get("present"), "count": entry.get("count"), "current_holder": entry.get("current_holder"), "attached_to": entry.get("attached_to"), "location": entry.get("location")}})


def _sync_asset_state_to_object_state(state: dict[str, Any]) -> None:
    for asset_id, asset in (state.get("asset_state", {}) or {}).items():
        if not isinstance(asset, dict):
            continue
        count = 1
        if asset_id == "gold_leaf":
            count = int(asset.get("on_prince_percent", 100) or 0)
        entry = _object_entry(state, str(asset_id))
        entry.update({
            "present": bool(asset.get("present", True)) and count != 0,
            "count": count,
            "canonical_owner": asset.get("origin_holder") or "prince_statue",
            "current_holder": asset.get("current_holder"),
            "attached_to": asset.get("attached_to"),
            "location": asset.get("current_holder"),
            "unique": asset_id != "gold_leaf",
            "last_event": asset.get("delivery_event") or asset.get("transfer_event") or entry.get("last_event", "init"),
            "history": deepcopy(asset.get("history", entry.get("history", []))),
        })


def _adjust_symbol_metric(state: dict[str, Any], key: str, amount: int) -> None:
    symbols = state.setdefault("symbol_state", {})
    symbols[key] = max(0, min(100, int(symbols.get(key, 0) or 0) + int(amount)))


def _set_swallow_life_force(state: dict[str, Any], value: int) -> None:
    value = max(0, min(100, int(value)))
    state.setdefault("character_state", {}).setdefault("swallow", {})["life_force"] = value
    state.setdefault("symbol_state", {})["swallow_life_force"] = value


def _decrease_swallow_life_force(state: dict[str, Any], amount: int) -> None:
    current = int(state.setdefault("character_state", {}).setdefault("swallow", {}).get("life_force", 100) or 100)
    _set_swallow_life_force(state, current - int(amount))


def _sync_prince_beauty_symbol(state: dict[str, Any]) -> None:
    beauty = int(_get_path(state, "prince.beauty_level") or 100)
    loss = max(0, 100 - beauty)
    state.setdefault("character_state", {}).setdefault("prince", {})["beauty_level"] = beauty
    state.setdefault("character_state", {}).setdefault("prince", {})["beauty_loss_degree"] = loss
    symbol = "radiant" if beauty >= 80 else "fading" if beauty >= 50 else "stripped" if beauty >= 20 else "ruined"
    state.setdefault("symbol_state", {})["prince_beauty"] = symbol


def _append_emotion_history(state: dict[str, Any], character_id: str, emotion: str, event: dict[str, Any] | None = None) -> None:
    character = state.setdefault("character_state", {}).setdefault(character_id, {})
    history = character.setdefault("emotion_history", [])
    if not history or history[-1].get("emotion") != emotion:
        history.append({
            "scene_number": event.get("scene_number") if isinstance(event, dict) else None,
            "event": event.get("type") if isinstance(event, dict) else None,
            "emotion": emotion,
        })


def _set_emotion(state: dict[str, Any], character_id: str, emotion: str, event: dict[str, Any] | None = None) -> None:
    state.setdefault("emotion_state", {})[character_id] = emotion
    state.setdefault("character_state", {}).setdefault(character_id, {})["emotion"] = emotion
    _append_emotion_history(state, character_id, emotion, event)
    if character_id in state and isinstance(state[character_id], dict):
        state[character_id]["emotion"] = emotion


def _relationship_pair(state: dict[str, Any], pair_key: str = "prince_swallow") -> dict[str, Any]:
    relationship = state.setdefault("relationship_state", {}).setdefault(pair_key, {})
    relationship.setdefault("from_character", "prince")
    relationship.setdefault("to_character", "swallow")
    relationship.setdefault("relation_type", "companion")
    relationship.setdefault("met", False)
    relationship.setdefault("trust_level", 0)
    relationship.setdefault("loyalty_level", 0)
    relationship.setdefault("conflict_level", 0)
    relationship.setdefault("affection_level", 0)
    relationship.setdefault("commitment", "none")
    relationship.setdefault("bond", "strangers")
    relationship.setdefault("swallow_committed_to_prince", False)
    relationship.setdefault("relationship_phase", relationship.get("bond", "strangers"))
    relationship.setdefault("history", [])
    return relationship


def _update_relationship(
    state: dict[str, Any],
    event: dict[str, Any],
    *,
    trust_level: int | None = None,
    loyalty_level: int | None = None,
    affection_level: int | None = None,
    commitment: str | None = None,
    bond: str | None = None,
    met: bool | None = None,
    committed: bool | None = None,
) -> None:
    relationship = _relationship_pair(state)
    before = {
        "trust_level": relationship.get("trust_level"),
        "loyalty_level": relationship.get("loyalty_level"),
        "affection_level": relationship.get("affection_level"),
        "bond": relationship.get("bond"),
    }
    for key, value in (("trust_level", trust_level), ("loyalty_level", loyalty_level), ("affection_level", affection_level)):
        if value is not None:
            relationship[key] = max(int(relationship.get(key, 0) or 0), max(0, min(100, int(value))))
    if met is not None:
        relationship["met"] = bool(met)
    if commitment is not None:
        relationship["commitment"] = commitment
    if bond is not None:
        relationship["bond"] = bond
        relationship["relationship_phase"] = bond
        state.setdefault("symbol_state", {})["relationship_phase"] = bond
    if committed is not None:
        relationship["swallow_committed_to_prince"] = bool(committed)
    relationship.setdefault("history", []).append({
        "scene_number": event.get("scene_number"),
        "event": event.get("type"),
        "from": before,
        "to": {
            "trust_level": relationship.get("trust_level"),
            "loyalty_level": relationship.get("loyalty_level"),
            "affection_level": relationship.get("affection_level"),
            "bond": relationship.get("bond"),
        },
    })


def _remember_event(state: dict[str, Any], memory_key: str, event: dict[str, Any], *, details: dict[str, Any] | None = None) -> None:
    memory = state.setdefault("memory_state", {})
    if memory_key not in memory:
        memory[memory_key] = {
            "scene_number": event.get("scene_number"),
            "scenes_elapsed": 0,
            "event": event.get("type"),
            "source_text": _strip_markdown(event.get("source_text", "")),
            "details": details or {},
            "callbacks": [],
        }


def _advance_memory_clock(state: dict[str, Any], current_scene_number: int) -> None:
    for entry in state.setdefault("memory_state", {}).values():
        if isinstance(entry, dict) and isinstance(entry.get("scene_number"), int):
            entry["scenes_elapsed"] = max(0, current_scene_number - int(entry["scene_number"]))


def _add_memory_callback(state: dict[str, Any], memory_key: str, event: dict[str, Any], callback_type: str) -> None:
    memory = state.setdefault("memory_state", {})
    if memory_key not in memory:
        return
    callbacks = memory[memory_key].setdefault("callbacks", [])
    callbacks.append({
        "scene_number": event.get("scene_number"),
        "event": event.get("type"),
        "callback_type": callback_type,
    })


def _increase_character_growth(state: dict[str, Any], character_id: str, field: str, amount: int) -> None:
    character = state.setdefault("character_state", {}).setdefault(character_id, {})
    current = int(character.get(field, 0) or 0)
    character[field] = max(0, min(100, current + int(amount)))


def _ensure_consequence(state: dict[str, Any], key: str, event: dict[str, Any], beneficiary: str, result: str) -> None:
    consequences = state.setdefault("consequence_state", {})
    if key not in consequences:
        consequences[key] = {
            "cause_event": event.get("type"),
            "delivery_event": None,
            "beneficiary": beneficiary,
            "result": result,
            "resolved": False,
            "scene_number": event.get("scene_number"),
            "resolved_scene_number": None,
            "history": [],
        }
    consequences[key].setdefault("history", []).append({
        "scene_number": event.get("scene_number"),
        "event": event.get("type"),
        "status": "created" if not consequences[key].get("resolved") else "already_resolved",
    })


def _resolve_consequence(state: dict[str, Any], key: str, event: dict[str, Any], delivery_event: str, beneficiary: str, result: str) -> None:
    consequences = state.setdefault("consequence_state", {})
    consequence = consequences.setdefault(key, {
        "cause_event": None,
        "delivery_event": None,
        "beneficiary": beneficiary,
        "result": result,
        "resolved": False,
        "scene_number": None,
        "resolved_scene_number": None,
        "history": [],
    })
    consequence["delivery_event"] = delivery_event
    consequence["beneficiary"] = beneficiary
    consequence["result"] = result
    consequence["resolved"] = True
    consequence["resolved_scene_number"] = event.get("scene_number")
    consequence.setdefault("history", []).append({
        "scene_number": event.get("scene_number"),
        "event": event.get("type"),
        "status": "resolved",
        "beneficiary": beneficiary,
        "result": result,
    })


def _theme_state(state: dict[str, Any]) -> dict[str, int]:
    theme_state = state.setdefault("theme_state", {})
    for theme in ("sacrifice", "compassion", "charity", "love", "redemption"):
        theme_state.setdefault(theme, 0)
    return theme_state


def _add_theme_score(state: dict[str, Any], theme: str, amount: int) -> None:
    theme_state = _theme_state(state)
    theme_state[theme] = max(0, int(theme_state.get(theme, 0) or 0) + int(amount))


def _set_symbol(state: dict[str, Any], symbol_key: str, meaning: str, event: dict[str, Any]) -> None:
    symbol_state = state.setdefault("symbol_state", {})
    symbol_state[symbol_key] = meaning
    symbol_state.setdefault("history", []).append({
        "scene_number": event.get("scene_number"),
        "event": event.get("type"),
        "symbol": symbol_key,
        "meaning": meaning,
    })


def _advance_character_arc(state: dict[str, Any], arc_key: str, stage: str, event: dict[str, Any]) -> None:
    arc_state = state.setdefault("character_arc_state", {})
    arc = arc_state.setdefault(arc_key, [])
    if stage not in arc:
        arc.append(stage)
    arc_state.setdefault("history", []).append({
        "scene_number": event.get("scene_number"),
        "event": event.get("type"),
        "arc": arc_key,
        "stage": stage,
    })


def _register_callback(state: dict[str, Any], key: str, event: dict[str, Any], promise_type: str, expected_resolution: str) -> None:
    callback_state = state.setdefault("callback_state", {})
    callback_state.setdefault(key, {
        "promise_type": promise_type,
        "expected_resolution": expected_resolution,
        "registered_scene_number": event.get("scene_number"),
        "source_event": event.get("type"),
        "resolved": False,
        "resolution_event": None,
        "resolved_scene_number": None,
        "history": [],
    })
    callback_state[key].setdefault("history", []).append({"scene_number": event.get("scene_number"), "event": event.get("type"), "status": "registered"})


def _resolve_callback(state: dict[str, Any], key: str, event: dict[str, Any], resolution_type: str) -> None:
    callback = state.setdefault("callback_state", {}).get(key)
    if not isinstance(callback, dict):
        return
    callback["resolved"] = True
    callback["resolution_event"] = event.get("type")
    callback["resolved_scene_number"] = event.get("scene_number")
    callback["resolution_type"] = resolution_type
    callback.setdefault("history", []).append({"scene_number": event.get("scene_number"), "event": event.get("type"), "status": "resolved", "resolution_type": resolution_type})


def _apply_event(state: dict[str, Any], event: dict[str, Any]) -> None:
    typ = event.get("type")
    entity = event.get("entity", "")
    delta = event.get("state_delta") or {}
    if delta:
        if "ruby" in delta:
            _set_path(state, "prince.ruby", delta["ruby"])
            if delta["ruby"] is False:
                _transfer_asset(state, "ruby", event, "swallow", attached_to=None)
                _remember_event(state, "ruby_removed", event, details={"asset": "ruby"})
                _ensure_consequence(state, "ruby_charity", event, "poor_child", "poor_child_helped")
                _add_theme_score(state, "sacrifice", 1)
                _set_symbol(state, "ruby", "sacrifice_beginning", event)
                _advance_character_arc(state, "prince_arc", "generous", event)
                _advance_character_arc(state, "prince_arc", "sacrificial", event)
                _increase_character_growth(state, "swallow", "maturity_level", 10)
                _set_emotion(state, "swallow", "loyal")
                _set_emotion(state, "prince", "sorrowful")
                _adjust_symbol_metric(state, "sacrifice_degree", 20)
                _decrease_swallow_life_force(state, 5)
                _update_relationship(state, event, met=True, trust_level=50, loyalty_level=40, affection_level=45, commitment="helping", bond="helper")
        if "left_sapphire" in delta:
            _set_path(state, "prince.left_sapphire", delta["left_sapphire"])
            if delta["left_sapphire"] is False:
                _transfer_asset(state, "left_sapphire", event, "swallow", attached_to=None)
                _remember_event(state, "left_sapphire_removed", event, details={"asset": "left_sapphire"})
                _ensure_consequence(state, "left_sapphire_charity", event, "playwright", "playwright_helped")
                _add_theme_score(state, "sacrifice", 1)
                _set_symbol(state, "left_sapphire", "deep_sacrifice", event)
                _advance_character_arc(state, "prince_arc", "sacrificial", event)
                _increase_character_growth(state, "swallow", "maturity_level", 12)
                _set_emotion(state, "swallow", "loyal")
                _set_emotion(state, "prince", "sorrowful")
                _adjust_symbol_metric(state, "sacrifice_degree", 20)
                _decrease_swallow_life_force(state, 8)
                _update_relationship(state, event, met=True, trust_level=65, loyalty_level=60, affection_level=60, commitment="helping", bond="helper")
        if "right_sapphire" in delta:
            _set_path(state, "prince.right_sapphire", delta["right_sapphire"])
            if delta["right_sapphire"] is False:
                _transfer_asset(state, "right_sapphire", event, "swallow", attached_to=None)
                _remember_event(state, "right_sapphire_removed", event, details={"asset": "right_sapphire"})
                _ensure_consequence(state, "right_sapphire_charity", event, "match_girl", "match_girl_helped")
                _add_theme_score(state, "sacrifice", 1)
                _set_symbol(state, "right_sapphire", "deep_sacrifice", event)
                _advance_character_arc(state, "prince_arc", "sacrificial", event)
                _increase_character_growth(state, "swallow", "maturity_level", 12)
                _set_emotion(state, "swallow", "loyal")
                _set_emotion(state, "prince", "sorrowful")
                _adjust_symbol_metric(state, "sacrifice_degree", 20)
                _decrease_swallow_life_force(state, 8)
                _update_relationship(state, event, met=True, trust_level=80, loyalty_level=75, affection_level=75, commitment="helping", bond="helper")
        if "gold_leaf_delta" in delta:
            current = int(_get_path(state, "prince.gold_leaf_percent") or 100)
            new_gold = max(0, current + int(delta["gold_leaf_delta"]))
            _set_path(state, "prince.gold_leaf_percent", new_gold)
            asset = state.setdefault("asset_state", {}).setdefault("gold_leaf", {})
            asset["on_prince_percent"] = new_gold
            asset["current_holder"] = "distributed_to_poor"
            asset["attached_to_prince"] = new_gold > 0
            asset["transfer_event"] = event.get("type")
            _append_asset_history(state, "gold_leaf", event, "prince_statue", "distributed_to_poor")
            _sync_prince_beauty_symbol(state)
            _remember_event(state, "gold_leaf_removed", event, details={"asset": "gold_leaf"})
            _ensure_consequence(state, "gold_leaf_charity", event, "poor_people", "poor_people_helped")
            _add_theme_score(state, "sacrifice", 1)
            _set_symbol(state, "gold_leaf", "self_giving", event)
            _advance_character_arc(state, "prince_arc", "broken", event)
            _increase_character_growth(state, "swallow", "maturity_level", 8)
            _set_emotion(state, "prince", "sorrowful")
            _adjust_symbol_metric(state, "sacrifice_degree", 10)
            _decrease_swallow_life_force(state, 6)
        if "prince_beauty_level_delta" in delta:
            current = int(_get_path(state, "prince.beauty_level") or 100)
            _set_path(state, "prince.beauty_level", max(0, current + int(delta["prince_beauty_level_delta"])))
            _sync_prince_beauty_symbol(state)
        if "lead_exposed" in delta:
            _set_path(state, "prince.lead_exposed", delta["lead_exposed"])
            if delta["lead_exposed"] is True:
                _set_symbol(state, "lead_heart", "true_goodness", event)
                _advance_character_arc(state, "prince_arc", "broken", event)
        if "lead_heart" in delta:
            _set_path(state, "prince.lead_heart", delta["lead_heart"])
        if "swallow_alive" in delta:
            _set_path(state, "swallow.alive", delta["swallow_alive"])
            if delta["swallow_alive"] is False:
                _remember_event(state, "swallow_death", event)
                _add_theme_score(state, "sacrifice", 2)
                _add_theme_score(state, "love", 1)
                _advance_character_arc(state, "swallow_arc", "dead", event)
                _resolve_callback(state, "swallow_will_not_leave", event, "swallow_stays_until_death")
                _increase_character_growth(state, "swallow", "maturity_level", 25)
                _set_emotion(state, "swallow", "dead")
                _set_swallow_life_force(state, 0)
                _adjust_symbol_metric(state, "sacrifice_degree", 10)
                _update_relationship(state, event, met=True, trust_level=100, loyalty_level=100, affection_level=100, commitment="sacrificial", bond="sacrificial_love", committed=True)
        if "heavenly_resolution" in delta:
            _remember_event(state, "heavenly_resolution", event)
            _add_memory_callback(state, "swallow_commitment", event, "resolved")
            _add_memory_callback(state, "swallow_death", event, "resolved")
            _add_theme_score(state, "redemption", 2)
            _set_symbol(state, "heaven", "redemption", event)
            _advance_character_arc(state, "prince_arc", "redeemed", event)
            _advance_character_arc(state, "swallow_arc", "redeemed", event)
            _increase_character_growth(state, "prince", "spiritual_growth_level", 100)
            _set_emotion(state, "prince", "redeemed")
            _set_emotion(state, "swallow", "redeemed")
            _update_relationship(state, event, met=True, trust_level=100, loyalty_level=100, affection_level=100, commitment="redeemed", bond="sacrificial_love", committed=True)
        if "deliver_asset" in delta:
            delivered_asset = str(delta["deliver_asset"])
            _deliver_asset(state, delivered_asset, event, str(delta.get("current_holder") or "recipient"))
            callback_map = {
                "ruby": "ruby_removed",
                "left_sapphire": "left_sapphire_removed",
                "right_sapphire": "right_sapphire_removed",
                "gold_leaf": "gold_leaf_removed",
            }
            consequence_map = {
                "ruby": ("ruby_charity", "poor_child", "poor_child_helped"),
                "left_sapphire": ("left_sapphire_charity", "playwright", "playwright_helped"),
                "right_sapphire": ("right_sapphire_charity", "match_girl", "match_girl_helped"),
                "gold_leaf": ("gold_leaf_charity", "poor_people", "poor_people_helped"),
            }
            if delivered_asset in callback_map:
                _add_memory_callback(state, callback_map[delivered_asset], event, "delivered")
            _add_theme_score(state, "charity", 1)
            if delivered_asset in consequence_map:
                consequence_key, beneficiary, result = consequence_map[delivered_asset]
                _resolve_consequence(state, consequence_key, event, str(event.get("type")), beneficiary, result)
                _add_theme_score(state, "compassion", 1)
            _increase_character_growth(state, "swallow", "maturity_level", 8)
            _update_relationship(state, event, met=True, trust_level=75, loyalty_level=70, affection_level=70, commitment="helping", bond="helper")
        if "relationship_stage" in delta:
            stage = delta["relationship_stage"]
            if stage == "met":
                _update_relationship(state, event, met=True, trust_level=10, loyalty_level=0, affection_level=10, commitment="aware", bond="strangers")
            elif stage == "helper":
                _update_relationship(state, event, met=True, trust_level=50, loyalty_level=40, affection_level=45, commitment="helping", bond="helper")
            elif stage == "committed":
                _remember_event(state, "swallow_commitment", event)
                _register_callback(state, "swallow_will_not_leave", event, "promise", "swallow_stays_until_death")
                _add_theme_score(state, "love", 1)
                _set_symbol(state, "swallow", "loyal_love", event)
                _advance_character_arc(state, "swallow_arc", "loyal", event)
                _advance_character_arc(state, "swallow_arc", "devoted", event)
                _increase_character_growth(state, "swallow", "maturity_level", 20)
                _update_relationship(state, event, met=True, trust_level=90, loyalty_level=90, affection_level=90, commitment="staying", bond="devoted_friend", committed=True)
            elif stage == "sacrificial_love":
                _remember_event(state, "swallow_commitment", event)
                _register_callback(state, "swallow_will_not_leave", event, "promise", "swallow_stays_until_death")
                _add_theme_score(state, "love", 1)
                _set_symbol(state, "swallow", "loyal_love", event)
                _advance_character_arc(state, "swallow_arc", "loyal", event)
                _advance_character_arc(state, "swallow_arc", "devoted", event)
                _increase_character_growth(state, "swallow", "maturity_level", 25)
                _update_relationship(state, event, met=True, trust_level=100, loyalty_level=100, affection_level=100, commitment="sacrificial", bond="sacrificial_love", committed=True)
        if (_get_path(state, "prince.gold_leaf_percent") or 100) <= 10:
            _set_path(state, "prince.lead_exposed", True)
        return

    if typ in {"object_appear", "object_remove", "object_transfer", "object_restore", "object_duplicate"}:
        object_id = str(delta.get("object_id") or event.get("object_id") or "object")
        if typ == "object_remove":
            _record_object_event(state, object_id, event, present=False, count=0, holder=None, attached_to=None)
        elif typ == "object_duplicate":
            _record_object_event(state, object_id, event, present=True, count=int(delta.get("count", 2) or 2))
        elif typ == "object_transfer":
            _record_object_event(state, object_id, event, present=True, holder=str(delta.get("current_holder") or "transferred"), attached_to=None)
        else:
            _record_object_event(state, object_id, event, present=True, count=max(1, int(delta.get("count", 1) or 1)))
        return

    if typ == "remove":
        _set_path(state, entity, False)
    elif typ == "set":
        _set_path(state, entity, event.get("value"))
        if entity.startswith("objects.") and entity.endswith(".present"):
            object_id = entity.split(".")[1]
            _record_object_event(state, object_id, event, present=bool(event.get("value")), count=1 if event.get("value") else 0)
    elif typ == "decrease":
        current = _get_path(state, entity)
        if isinstance(current, (int, float)):
            _set_path(state, entity, max(0, int(current) - int(event.get("amount", 0))))
            if entity == "prince.gold_leaf_percent" and _get_path(state, entity) <= 10:
                _set_path(state, "prince.lead_exposed", True)


def _clamp_happy_prince_invariants(before: dict[str, Any], after: dict[str, Any]) -> None:
    """Removed Happy Prince valuables never regenerate without an explicit restoration system."""
    before_prince = before.get("prince", {})
    after_prince = after.setdefault("prince", {})
    for key in ("ruby", "left_sapphire", "right_sapphire"):
        if before_prince.get(key) is False:
            after_prince[key] = False
    if isinstance(before_prince.get("gold_leaf_percent"), int):
        after_prince["gold_leaf_percent"] = min(
            int(after_prince.get("gold_leaf_percent", before_prince["gold_leaf_percent"])),
            int(before_prince["gold_leaf_percent"]),
        )
    if isinstance(before_prince.get("beauty_level"), int):
        after_prince["beauty_level"] = min(
            int(after_prince.get("beauty_level", before_prince["beauty_level"])),
            int(before_prince["beauty_level"]),
        )
    gold_leaf_percent = int(after_prince.get("gold_leaf_percent", 100))
    if gold_leaf_percent >= 100:
        after_prince["lead_exposed"] = False
    elif gold_leaf_percent <= 10:
        after_prince["lead_exposed"] = True


def _apply_blueprint_asset_state(state: dict[str, Any], scene_context: dict[str, Any] | None) -> None:
    """Trust the blueprint's deterministic asset_state_after for generic stories.

    The duration engine already computed exact holder transitions from the
    structure's asset_transfers, so we sync the ledger to it instead of parsing
    narration. This keeps continuity/vision QA anchored to real object movement.
    """
    if not isinstance(scene_context, dict):
        return
    asset_state_after = scene_context.get("asset_state_after") or {}
    if not isinstance(asset_state_after, dict):
        return
    ledger_assets = state.setdefault("asset_state", {})
    for asset_id, contract_state in asset_state_after.items():
        if not isinstance(contract_state, dict):
            continue
        asset = ledger_assets.setdefault(asset_id, {"present": True, "history": []})
        holder = contract_state.get("current_holder")
        present = contract_state.get("present", True)
        prev_holder = asset.get("current_holder")
        if holder is not None and holder != prev_holder:
            asset.setdefault("history", []).append({"from": prev_holder, "to": holder})
            asset["current_holder"] = holder
        asset["present"] = bool(present)


def build_story_state_trace(script: Script, topic: str = "", story_blueprint: dict[str, Any] | None = None, story_structure: Any | None = None) -> dict[str, Any]:
    ruleset = (story_blueprint or {}).get("ruleset") or detect_story_ruleset(topic, script)
    state = _initial_state(ruleset, story_structure)
    scene_contexts = _scene_context_map(story_blueprint)
    scenes: list[dict[str, Any]] = []

    for scene in script.scenes:
        before = deepcopy(state)
        scene_number = int(scene.scene_number)
        scene_context = scene_contexts.get(scene_number)
        events = extract_story_events(scene, ruleset, before, scene_context=scene_context)
        for event in events:
            _apply_event(state, event)
        if ruleset == HAPPY_PRINCE_RULESET:
            _clamp_happy_prince_invariants(before, state)
            _sync_prince_beauty_symbol(state)
            _sync_asset_state_to_object_state(state)
        else:
            _apply_blueprint_asset_state(state, scene_context)
            for object_id in list(state.get("objects", {}).keys()):
                _object_entry(state, object_id)
        _advance_memory_clock(state, int(scene.scene_number))
        scenes.append({
            "scene_number": scene.scene_number,
            "before": before,
            "events": events,
            "after": deepcopy(state),
            "visual_state_tag": _extract_visual_state(scene.image_prompt),
        })

    return {
        "ruleset": ruleset,
        "initial_state": _initial_state(ruleset, story_structure),
        "scene_states": scenes,
        "final_state": deepcopy(state),
    }


def _flatten_happy_prince_state(state: dict[str, Any]) -> dict[str, Any]:
    prince = state.get("prince", {})
    swallow = state.get("swallow", {})
    return {
        "ruby": bool(prince.get("ruby", True)),
        "left_sapphire": bool(prince.get("left_sapphire", True)),
        "right_sapphire": bool(prince.get("right_sapphire", True)),
        "gold": int(prince.get("gold_leaf_percent", 100)),
        "gold_leaf": int(prince.get("gold_leaf_percent", 100)),
        "lead_heart": bool(prince.get("lead_heart", True)),
        "lead_exposed": bool(prince.get("lead_exposed", False)),
        "prince_beauty_level": int(prince.get("beauty_level", 100)),
        "swallow_alive": bool(swallow.get("alive", True)),
        "sacrifice_degree": int(state.get("symbol_state", {}).get("sacrifice_degree", 0) or 0),
        "swallow_life_force": int(state.get("character_state", {}).get("swallow", {}).get("life_force", state.get("symbol_state", {}).get("swallow_life_force", 100)) or 0),
        "prince_beauty_loss_degree": int(state.get("character_state", {}).get("prince", {}).get("beauty_loss_degree", max(0, 100 - int(prince.get("beauty_level", 100)))) or 0),
        "relationship_phase": state.get("relationship_state", {}).get("prince_swallow", {}).get("relationship_phase", "strangers"),
        "swallow_living_bird": bool(swallow.get("is_living_bird", True)),
        "swallow_blue_feathers": bool(swallow.get("blue_feathers", True)),
        "swallow_white_chest": bool(swallow.get("white_chest", True)),
    }


def _flatten_generic_state(state: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(state)


def _ledger_state_for_ruleset(state: dict[str, Any], ruleset: str | None) -> dict[str, Any]:
    if ruleset == HAPPY_PRINCE_RULESET:
        return _flatten_happy_prince_state(state)
    return _flatten_generic_state(state)


def _format_bool(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def format_scene_state_line(scene_number: int, state: dict[str, Any]) -> str:
    ordered_keys = [
        "ruby", "left_sapphire", "right_sapphire", "gold_leaf", "lead_heart", "lead_exposed",
        "prince_beauty_level", "swallow_alive", "swallow_living_bird", "swallow_blue_feathers", "swallow_white_chest",
    ]
    parts = [f"scene_{scene_number:02d}"]
    keys = [key for key in ordered_keys if key in state] + [key for key in state.keys() if key not in ordered_keys]
    for key in keys:
        value = state[key]
        if isinstance(value, dict):
            continue
        parts.append(f"{key}={_format_bool(value)}")
    return " ".join(parts)


def _character_state_for_ruleset(state: dict[str, Any], ruleset: str | None) -> dict[str, Any]:
    if ruleset == HAPPY_PRINCE_RULESET:
        if isinstance(state.get("character_state"), dict):
            character_state = deepcopy(state["character_state"])
        else:
            character_state = {}
        prince = state.get("prince", {})
        swallow = state.get("swallow", {})
        character_state.setdefault("prince", {})
        character_state["prince"].update({
            "is_statue": bool(prince.get("is_statue", True)),
            "beauty_level": int(prince.get("beauty_level", 100)),
            "beauty_loss_degree": max(0, 100 - int(prince.get("beauty_level", 100))),
            "emotion": state.get("emotion_state", {}).get("prince", prince.get("emotion", "sorrowful")),
        })
        character_state.setdefault("swallow", {})
        character_state["swallow"].update({
            "alive": bool(swallow.get("alive", True)),
            "is_living_bird": bool(swallow.get("is_living_bird", True)),
            "blue_feathers": bool(swallow.get("blue_feathers", True)),
            "white_chest": bool(swallow.get("white_chest", True)),
            "life_force": int(character_state.get("swallow", {}).get("life_force", state.get("symbol_state", {}).get("swallow_life_force", 100)) or 0),
            "emotion": state.get("emotion_state", {}).get("swallow", swallow.get("emotion", "loyal")),
        })
        return character_state
    return deepcopy(state.get("character_state", state.get("characters", {})))


def _asset_state_for_ruleset(state: dict[str, Any], ruleset: str | None) -> dict[str, Any]:
    if ruleset == HAPPY_PRINCE_RULESET:
        asset_state = deepcopy(state.get("asset_state", {})) if isinstance(state.get("asset_state"), dict) else {}
        prince = state.get("prince", {})
        defaults = {
            "ruby": (bool(prince.get("ruby", True)), "prince_statue"),
            "left_sapphire": (bool(prince.get("left_sapphire", True)), "prince_left_eye"),
            "right_sapphire": (bool(prince.get("right_sapphire", True)), "prince_right_eye"),
        }
        for asset_id, (attached, attached_to) in defaults.items():
            asset = asset_state.setdefault(asset_id, {})
            asset.setdefault("present", True)
            asset["attached_to_prince"] = attached
            asset["attached_to"] = attached_to if attached else None
            asset.setdefault("origin_holder", attached_to)
            asset.setdefault("current_holder", attached_to if attached else "transferred")
            asset.setdefault("transfer_event", None)
            asset.setdefault("delivery_event", None)
            asset.setdefault("history", [])
        gold = asset_state.setdefault("gold_leaf", {})
        gold.setdefault("present", True)
        gold["on_prince_percent"] = int(prince.get("gold_leaf_percent", 100))
        gold.setdefault("current_holder", "prince_statue" if gold["on_prince_percent"] == 100 else "distributed_to_poor")
        gold.setdefault("origin_holder", "prince_statue")
        gold.setdefault("transfer_event", None)
        gold.setdefault("delivery_event", None)
        gold.setdefault("history", [])
        lead = asset_state.setdefault("lead_heart", {})
        lead["present"] = bool(prince.get("lead_heart", True))
        lead["lead_exposed"] = bool(prince.get("lead_exposed", False))
        lead.setdefault("current_holder", "prince_statue")
        lead.setdefault("history", [])
        return asset_state
    return deepcopy(state.get("asset_state", state.get("objects", {})))


def build_scene_state_ledger(trace: dict[str, Any]) -> list[dict[str, Any]]:
    ruleset = trace.get("ruleset")
    rows: list[dict[str, Any]] = []
    for scene_state in trace.get("scene_states", []):
        scene_number = int(scene_state["scene_number"])
        state = _ledger_state_for_ruleset(scene_state.get("after", {}), ruleset)
        state.setdefault("character_state", _character_state_for_ruleset(scene_state.get("after", {}), ruleset))
        state.setdefault("asset_state", _asset_state_for_ruleset(scene_state.get("after", {}), ruleset))
        state.setdefault("objects", deepcopy(scene_state.get("after", {}).get("objects", {})))
        state.setdefault("event_state", {"events": scene_state.get("events", [])})
        state.setdefault("emotion_state", deepcopy(scene_state.get("after", {}).get("emotion_state", {})))
        state.setdefault("relationship_state", deepcopy(scene_state.get("after", {}).get("relationship_state", {})))
        state.setdefault("memory_state", deepcopy(scene_state.get("after", {}).get("memory_state", {})))
        state.setdefault("consequence_state", deepcopy(scene_state.get("after", {}).get("consequence_state", {})))
        state.setdefault("theme_state", deepcopy(scene_state.get("after", {}).get("theme_state", {})))
        state.setdefault("symbol_state", deepcopy(scene_state.get("after", {}).get("symbol_state", {})))
        state.setdefault("character_arc_state", deepcopy(scene_state.get("after", {}).get("character_arc_state", {})))
        state.setdefault("callback_state", deepcopy(scene_state.get("after", {}).get("callback_state", {})))
        rows.append({
            "scene_number": scene_number,
            "scene_id": f"scene_{scene_number:02d}",
            "state": state,
            "state_line": format_scene_state_line(scene_number, state),
            "events": scene_state.get("events", []),
        })
    return rows


def build_story_state_ledger_artifact(trace: dict[str, Any]) -> dict[str, Any]:
    ledger = build_scene_state_ledger(trace)
    return {
        "ruleset": trace.get("ruleset"),
        "ledger": ledger,
        "summary": {
            "total_scenes": len(ledger),
            "final_state": ledger[-1]["state"] if ledger else {},
        },
    }


def build_story_state_timeline_artifact(trace: dict[str, Any]) -> dict[str, Any]:
    timeline: dict[str, Any] = {}
    for row in build_scene_state_ledger(trace):
        state = row["state"]
        timeline[row["scene_id"]] = {
            "ruby": state.get("ruby"),
            "left_sapphire": state.get("left_sapphire"),
            "right_sapphire": state.get("right_sapphire"),
            "gold": state.get("gold_leaf"),
            "gold_leaf": state.get("gold_leaf"),
            "lead_heart": state.get("lead_heart"),
            "lead_exposed": state.get("lead_exposed"),
            "prince_beauty_level": state.get("prince_beauty_level"),
            "swallow_alive": state.get("swallow_alive"),
            "character_state": state.get("character_state", {}),
            "asset_state": state.get("asset_state", {}),
            "object_lifetime_state": state.get("objects", {}),
            "objects": state.get("objects", {}),
            "event_state": state.get("event_state", {}),
            "emotion_state": state.get("emotion_state", {}),
            "relationship_state": state.get("relationship_state", {}),
            "memory_state": state.get("memory_state", {}),
            "consequence_state": state.get("consequence_state", {}),
            "theme_state": state.get("theme_state", {}),
            "symbol_state": state.get("symbol_state", {}),
            "character_arc_state": state.get("character_arc_state", {}),
            "callback_state": state.get("callback_state", {}),
            "flat_state": {key: value for key, value in state.items() if key not in {"character_state", "asset_state", "object_lifetime_state", "event_state", "emotion_state", "relationship_state", "memory_state", "consequence_state", "theme_state", "symbol_state", "character_arc_state", "callback_state"}},
            "events": row.get("events", []),
        }
    return timeline


def _project_timeline_bucket(trace: dict[str, Any], bucket: str) -> dict[str, Any]:
    return {
        scene_id: {bucket: row.get(bucket, {})}
        for scene_id, row in build_story_state_timeline_artifact(trace).items()
    }


def build_theme_state_timeline_artifact(trace: dict[str, Any]) -> dict[str, Any]:
    return _project_timeline_bucket(trace, "theme_state")


def build_symbol_state_timeline_artifact(trace: dict[str, Any]) -> dict[str, Any]:
    return _project_timeline_bucket(trace, "symbol_state")


def build_object_lifetime_timeline_artifact(trace: dict[str, Any]) -> dict[str, Any]:
    return {
        scene_id: {"object_lifetime_state": row.get("object_lifetime_state", row.get("objects", {})), "events": row.get("events", [])}
        for scene_id, row in build_story_state_timeline_artifact(trace).items()
    }


def _first_marker(text: str, marker_map: dict[str, tuple[str, ...]]) -> str | None:
    lower = _norm(text)
    for value, markers in marker_map.items():
        if any(marker.lower() in lower for marker in markers):
            return value
    return None


def build_scene_transition_timeline_artifact(trace: dict[str, Any], script: Script | None = None) -> dict[str, Any]:
    scenes_by_number = {int(getattr(scene, "scene_number", 0) or 0): scene for scene in (getattr(script, "scenes", []) if script else [])}
    timeline: dict[str, Any] = {}
    previous: dict[str, Any] = {}
    for row in build_scene_state_ledger(trace):
        scene_number = int(row["scene_number"])
        scene = scenes_by_number.get(scene_number)
        text = _scene_text(scene) if scene else " ".join(str(event.get("source_text", "")) for event in row.get("events", []))
        state = {
            "time_of_day": _first_marker(text, TIME_MARKERS) or previous.get("time_of_day"),
            "weather": _first_marker(text, WEATHER_MARKERS) or previous.get("weather"),
            "location": _first_marker(text, LOCATION_MARKERS) or previous.get("location"),
            "camera_direction": _first_marker(text, CAMERA_MARKERS),
            "character_positions": {},
            "transition_justified": _has_any(text, ("meanwhile", "later", "next", "after", "suddenly", "다음", "잠시 후", "그러자", "이후", "장소", "시간")),
        }
        timeline[row["scene_id"]] = {"transition_state": state, "events": row.get("events", [])}
        previous = state
    return timeline


def build_director_composition_timeline_artifact(trace: dict[str, Any], script: Script | None = None) -> dict[str, Any]:
    timeline: dict[str, Any] = {}
    for row in build_scene_state_ledger(trace):
        events = row.get("events", [])
        event_types = {event.get("type") for event in events if isinstance(event, dict)}
        required_objects: list[str] = []
        required_action = None
        if "remove_ruby" in event_types:
            required_objects.append("ruby")
            required_action = "asset_transfer"
        if {"remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence"} & event_types:
            required_objects.append("sapphire")
            required_action = "asset_transfer"
        if "remove_gold_leaf" in event_types:
            required_objects.append("gold_leaf")
            # No required_action since the vision QA schema does not define a gold_leaf transfer field
        if "deliver_gold_leaf" in event_types:
            required_objects.append("gold_leaf")
            # No required_action since the vision QA schema does not define a gold_leaf transfer field
        for event in events:
            delta = event.get("state_delta") if isinstance(event, dict) else {}
            if isinstance(delta, dict) and delta.get("object_id"):
                required_objects.append(str(delta["object_id"]))
                if event.get("type") == "object_transfer":
                    required_action = "object_transfer"
        relationship = row.get("state", {}).get("relationship_state", {}).get("prince_swallow", {})
        if "deliver_gold_leaf" in event_types and "remove_gold_leaf" not in event_types:
            primary_subjects = ["swallow", "poor_people"]
        else:
            primary_subjects = ["prince", "swallow"] if relationship else []
        timeline[row["scene_id"]] = {"director_composition_state": {"primary_subjects": primary_subjects, "required_visible_objects": sorted(set(required_objects)), "required_action": required_action, "focus_mode": "close_transfer" if required_action else "story_focus", "must_show_emotional_link": bool(relationship.get("trust_level", 0) >= 50)}, "events": events}
    return timeline


def build_visual_style_timeline_artifact(trace: dict[str, Any], script: Script | None = None, visual_style: str | None = None) -> dict[str, Any]:
    baseline = {"render_style": visual_style or "consistent_storybook", "color_palette": "consistent", "brush_style": "consistent", "lighting_style": "consistent", "texture_style": "consistent"}
    timeline: dict[str, Any] = {"global_style_signature": baseline}
    for row in build_scene_state_ledger(trace):
        timeline[row["scene_id"]] = {"style_expectation": deepcopy(baseline)}
    return timeline


def build_character_arc_timeline_artifact(trace: dict[str, Any]) -> dict[str, Any]:
    return _project_timeline_bucket(trace, "character_arc_state")


def build_callback_timeline_artifact(trace: dict[str, Any]) -> dict[str, Any]:
    return _project_timeline_bucket(trace, "callback_state")


def build_emotion_state_timeline_artifact(trace: dict[str, Any]) -> dict[str, Any]:
    return _project_timeline_bucket(trace, "emotion_state")


def get_scene_state(trace: dict[str, Any], scene_number: int) -> dict[str, Any]:
    for row in build_scene_state_ledger(trace):
        if row["scene_number"] == scene_number:
            return row["state"]
    return {}


def _happy_prince_continuity_prompt(scene_number: int, state: dict[str, Any], events: list[dict[str, Any]] | None = None) -> str:
    ledger_state = _flatten_happy_prince_state(state)
    event_types = {event.get("type") for event in (events or [])}
    asset_state = _asset_state_for_ruleset(state, HAPPY_PRINCE_RULESET)
    character_state = _character_state_for_ruleset(state, HAPPY_PRINCE_RULESET)
    parts = [
        f"CURRENT SCENE STATE: {format_scene_state_line(scene_number, ledger_state)}.",
        "The Happy Prince is a statue, not a living human.",
        "The swallow is a living small bird with blue feathers and a white chest; NEVER render the swallow as a golden bird, metallic bird, statue bird, bronze bird, or stone bird.",
    ]
    if ledger_state["ruby"] is False:
        parts.append("The prince statue has NO ruby attached anywhere: no ruby on the sword, hilt, body, chest, hands, crown, or any part of the prince; show a clearly empty ruby socket where the red jewel used to be, and the ruby must not reappear on the statue.")
    if ledger_state["left_sapphire"] is False and ledger_state["right_sapphire"] is False:
        parts.append("Both sapphire eyes are missing; both eye sockets/details are empty, dull blind eye sockets; do NOT restore blue sapphire eyes or any blue jewels.")
    elif ledger_state["left_sapphire"] is False:
        parts.append("The left sapphire eye is missing; do not draw a blue jewel in the left eye; the left eye socket/detail is empty, dull, and blind-looking.")
    elif ledger_state["right_sapphire"] is False:
        parts.append("The right sapphire eye is missing; do not draw a blue jewel in the right eye; the right eye socket/detail is empty, dull, and blind-looking.")
    gold = int(ledger_state["gold_leaf"])
    if gold < 100:
        parts.append(f"Gold leaf is visibly reduced to {gold}%; show stripped gold leaf, patches of dull gray lead, and a shabby statue that is increasingly less beautiful.")
    if gold <= 20:
        parts.append("The statue must be mostly dull lead, mostly dull gray lead with only small gold traces, not a splendid gold statue.")
    if ledger_state["lead_heart"]:
        parts.append("The lead heart remains hidden inside the statue unless explicitly shown.")
    if ledger_state["lead_exposed"]:
        parts.append("Visible dull gray lead must be apparent; the statue must look damaged, not restored.")
    beauty = int(ledger_state["prince_beauty_level"])
    if beauty >= 80:
        parts.append(f"Prince beauty level is {beauty}/100: the statue may still look beautiful, but any removed jewels or gold loss must be clearly visible.")
    elif beauty >= 50:
        parts.append(f"Prince beauty level is {beauty}/100: the statue is noticeably less splendid, with partial stripped gold and dull worn areas.")
    elif beauty >= 20:
        parts.append(f"Prince beauty level is {beauty}/100: the statue should look shabby, damaged, mostly stripped, with clear dull lead patches.")
    else:
        parts.append(f"Prince beauty level is {beauty}/100: the statue is ruined and very poor-looking, mostly dull lead with barely any gold remaining.")
    if beauty < 50:
        parts.append("The statue should look shabby, damaged, and no longer splendid.")
    prince_emotion = character_state.get("prince", {}).get("emotion")
    swallow_emotion = character_state.get("swallow", {}).get("emotion")
    if prince_emotion:
        parts.append(f"Prince emotion state: {prince_emotion}; express this through the statue's pose and atmosphere without making him a living human.")
    if swallow_emotion and ledger_state["swallow_alive"]:
        parts.append(f"Swallow emotion state: {swallow_emotion}; show loyal, determined living-bird body language.")
    sacrifice_degree = int(symbol_state.get("sacrifice_degree", ledger_state.get("sacrifice_degree", 0)) or 0) if 'symbol_state' in locals() else int(ledger_state.get("sacrifice_degree", 0) or 0)
    swallow_life_force = int(ledger_state.get("swallow_life_force", 100) or 0)
    if sacrifice_degree >= 40:
        parts.append(f"Symbolic sacrifice degree is {sacrifice_degree}/100; the visual cost of sacrifice must be emotionally apparent, not decorative or casual.")
    if ledger_state["swallow_alive"] and swallow_life_force <= 70:
        parts.append(f"Swallow life force is {swallow_life_force}/100; show fatigue, cold, fragility, or strain while keeping the swallow a living bird.")
    if ledger_state.get("relationship_phase"):
        parts.append(f"Relationship phase: {ledger_state.get('relationship_phase')}; stage the characters according to this emotional relationship.")
    relationship = state.get("relationship_state", {}).get("prince_swallow", {}) if isinstance(state.get("relationship_state"), dict) else {}
    bond = relationship.get("bond")
    trust_level = int(relationship.get("trust_level", 0) or 0)
    loyalty_level = int(relationship.get("loyalty_level", 0) or 0)
    committed = relationship.get("swallow_committed_to_prince") is True
    if bond in ("helper", "devoted_friend", "sacrificial_love") or trust_level >= 50 or loyalty_level >= 40:
        parts.append("Relationship state: the prince and swallow are no longer strangers; show the swallow attentive to the prince, with visible care and cooperation.")
    if bond in ("devoted_friend", "sacrificial_love") or committed or loyalty_level >= 90:
        parts.append("The swallow stays close to the prince with visible loyalty and tenderness. The prince and swallow share a deep emotional bond. Do not depict them as strangers or unrelated figures.")
    if committed and ledger_state["swallow_alive"]:
        parts.append("Relationship commitment: swallow_committed_to_prince=true; the swallow should remain close, attentive, and emotionally connected to the prince in this earthly scene.")
    memory_state = state.get("memory_state", {}) if isinstance(state.get("memory_state"), dict) else {}
    ruby_memory = memory_state.get("ruby_removed", {})
    if isinstance(ruby_memory, dict) and int(ruby_memory.get("scenes_elapsed", 0) or 0) > 0:
        parts.append(f"Story memory: the ruby was removed {ruby_memory.get('scenes_elapsed')} scene(s) ago; this absence is established memory and must not visually reset.")
    commitment_memory = memory_state.get("swallow_commitment")
    if commitment_memory and isinstance(commitment_memory, dict):
        parts.append("Story memory: the swallow already committed to staying with the prince; preserve that remembered loyalty in the composition.")
    death_memory = memory_state.get("swallow_death")
    if death_memory and isinstance(death_memory, dict) and not _is_spiritual_scene(" ".join(event.get("source_text", "") for event in (events or []))):
        parts.append("Story memory: the swallow has died in the earthly story; do not show it alive unless this scene is explicitly spiritual or heavenly.")
    consequence_state = state.get("consequence_state", {}) if isinstance(state.get("consequence_state"), dict) else {}
    unresolved = [key for key, value in consequence_state.items() if isinstance(value, dict) and value.get("resolved") is not True]
    if unresolved:
        parts.append("Consequence state: the prince's sacrifice still needs a visible charitable purpose; do not make the removed gift feel meaningless or disconnected from helping someone.")
    resolved_results = [value.get("result") for value in consequence_state.values() if isinstance(value, dict) and value.get("resolved") is True and value.get("result")]
    if resolved_results:
        parts.append("Consequence state: prior sacrifices have helped beneficiaries; preserve the story logic that gifts create real help, not just object movement.")
    theme_state = state.get("theme_state", {}) if isinstance(state.get("theme_state"), dict) else {}
    if int(theme_state.get("sacrifice", 0) or 0) > 0 or int(theme_state.get("charity", 0) or 0) > 0 or int(theme_state.get("compassion", 0) or 0) > 0:
        parts.append("Theme state: preserve the story's themes of sacrifice, charity, and compassion; later scenes should not feel selfish, random, or disconnected from helping others.")
    if int(theme_state.get("love", 0) or 0) > 0:
        parts.append("Theme state: love is now an established theme; show tenderness, loyalty, and emotional warmth where the prince and swallow are involved.")
    if int(theme_state.get("redemption", 0) or 0) > 0:
        parts.append("Theme state: redemption is present; spiritual or ending scenes should feel redemptive and meaningful, not arbitrary.")
    symbol_state = state.get("symbol_state", {}) if isinstance(state.get("symbol_state"), dict) else {}
    if symbol_state.get("ruby") == "sacrifice_beginning":
        parts.append("Symbol state: Ruby symbolizes the prince's first sacrifice.")
    if symbol_state.get("lead_heart") == "true_goodness":
        parts.append("Symbol state: Lead heart symbolizes inner goodness.")
    if symbol_state.get("swallow") == "loyal_love":
        parts.append("Symbol state: The swallow symbolizes loyal love.")
    character_arc_state = state.get("character_arc_state", {}) if isinstance(state.get("character_arc_state"), dict) else {}
    prince_arc = character_arc_state.get("prince_arc", [])
    swallow_arc = character_arc_state.get("swallow_arc", [])
    if prince_arc:
        parts.append(f"Character arc state: prince arc stages so far are {', '.join(str(stage) for stage in prince_arc if stage != 'history')}.")
    if swallow_arc:
        parts.append(f"Character arc state: swallow arc stages so far are {', '.join(str(stage) for stage in swallow_arc if stage != 'history')}.")
    ruby_holder = asset_state.get("ruby", {}).get("current_holder")
    if ruby_holder == "swallow":
        parts.append("Ownership state: the ruby's current_holder is swallow, so the detached red ruby may appear in the swallow's beak and must never be attached to the prince.")
    elif ruby_holder and ruby_holder not in ("prince_statue", "prince"):
        parts.append(f"Ownership state: the ruby's current_holder is {ruby_holder}; it may appear with that recipient, never attached to the prince statue.")
    for sapphire_id in ("left_sapphire", "right_sapphire"):
        holder = asset_state.get(sapphire_id, {}).get("current_holder")
        if holder == "swallow":
            parts.append(f"Ownership state: {sapphire_id}'s current_holder is swallow, so a detached blue sapphire may appear in the swallow's beak and must never be in the prince eye.")
        elif holder and holder not in ("prince_statue", "prince_left_eye", "prince_right_eye"):
            parts.append(f"Ownership state: {sapphire_id}'s current_holder is {holder}; it may appear with that recipient, never restored to the prince eye.")
    # FIX 2: Correct swallow death timing — swallow dies at Scene 8, NOT Scene 7.
    # Scene 7 is the gold leaf delivery scene where swallow carries gold leaf to poor people.
    if "swallow_dies" in event_types:
        parts.append("The swallow has died in the earthly story; do not show it alive in a normal earthly scene unless this scene is explicitly spiritual/heavenly.")
    elif "deliver_gold_leaf" in event_types:
        # Scene 7: swallow is alive and carrying gold leaf to deliver
        parts.append("The swallow is alive and carrying gold leaf in its beak or feet, ready to deliver it to poor people.")
    if "remove_ruby" in event_types:
        parts.append("Asset transfer action for this scene: show the AFTER-REMOVAL state, not the before-removal moment. Do not crop out the prince statue, the clearly empty ruby socket on the sword hilt, or the living swallow carrying the bright red ruby in its beak or feet; all three must be visible in one close-up or mid-shot frame. The prince statue, sword, hilt, body, chest, hands, and crown have NO ruby anywhere. The ruby is already fully detached and separated from the prince; it must be held by the swallow, not touching the statue. Make the transfer readable at a glance with the empty socket and carried ruby visible simultaneously. Absolutely forbid any ruby still attached to the prince, sword, hilt, body, chest, hands, or crown; do NOT show the swallow pecking the prince face.")
    if "remove_left_sapphire" in event_types or ("remove_sapphire_sequence" in event_types and ledger_state["left_sapphire"] is False and ledger_state["right_sapphire"] is True):
        parts.append("Asset transfer action for this scene: show the swallow carrying a visible blue sapphire gemstone in its beak; the prince's left eye socket is empty; do NOT show the swallow pecking the prince face.")
    if "remove_right_sapphire" in event_types or ("remove_sapphire_sequence" in event_types and ledger_state["right_sapphire"] is False):
        parts.append("Asset transfer action for this scene: show the swallow carrying the second visible blue sapphire gemstone in its beak; both prince eye sockets are empty after removal; do NOT show the swallow pecking the prince face.")
    if "remove_gold_leaf" in event_types:
        parts.append("Gold leaf asset transfer action for this scene: use a medium-wide shot, not an extreme face close-up. The prince statue and the living swallow MUST be in the same frame with visible distance between them. The swallow is flying away from the prince, not toward the face. The swallow is already carrying detached bright yellow-gold leaf sheets in its beak or feet. Additional detached gold leaf sheets are already separated from the statue and floating between the prince and swallow. The swallow's beak must remain clearly separated from the prince statue's face with visible empty air between them. No physical contact between the swallow and the prince statue. Do not show the beak touching the prince face. Do not show pecking, biting, or scraping material directly from the face. Do not place the swallow's beak near the prince's nose, cheek, lips, or eye socket. Show the exact stripped patch on the prince statue where the gold leaf was removed, with dull gray lead exposed underneath. Make the action readable at a glance as carrying away already-detached gold leaf, not face contact. Do not crop out the swallow, the detached gold leaf, the visible air gap, or the stripped patch on the prince statue.")
    if "deliver_gold_leaf" in event_types and "remove_gold_leaf" not in event_types:
        parts.append("Gold leaf delivery action for this scene: use a medium-wide composition. The living swallow MUST be visible delivering a large bright yellow-gold leaf piece to poor people. The swallow is already carrying detached gold leaf sheets, not pecking or scraping the prince. The gold leaf must be clearly visible in the swallow's beak/feet or in the recipient's hands, and the poor recipients must be in the same frame. No physical contact between the swallow and the prince statue. Do not show the beak touching the prince face. This is a delivery scene; the prince statue may be absent, but the gold_leaf delivery action must be unmistakable at a glance.")
    return " ".join(parts)


def build_scene_continuity_prompt(scene_number: int, trace: dict[str, Any]) -> str:
    scene_state = next((s for s in trace.get("scene_states", []) if s.get("scene_number") == scene_number), None)
    if not scene_state:
        return ""
    state = scene_state.get("after", {})
    if trace.get("ruleset") == HAPPY_PRINCE_RULESET:
        return _happy_prince_continuity_prompt(scene_number, state, scene_state.get("events", []))
    ledger_state = _ledger_state_for_ruleset(state, trace.get("ruleset"))
    events = scene_state.get("events", [])
    if not events:
        return f"CURRENT SCENE STATE: {format_scene_state_line(scene_number, ledger_state)}."
    facts = [f"{event.get('entity')} changed by {event.get('reason')}" for event in events]
    return f"CURRENT SCENE STATE: {format_scene_state_line(scene_number, ledger_state)}. " + "; ".join(facts) + ". Do not restore removed, destroyed, or given-away items in later scenes."


def build_scene_continuity_prompt_map(trace: dict[str, Any]) -> dict[int, str]:
    return {
        int(scene["scene_number"]): build_scene_continuity_prompt(int(scene["scene_number"]), trace)
        for scene in trace.get("scene_states", [])
    }


def _add_issue(issues: list[dict[str, Any]], reason: str, scene_number: int, rule_id: str, expected_state: Any, observed_text: str) -> None:
    issues.append({
        "status": "FAIL",
        "reason": reason,
        "scene_number": scene_number,
        "rule_id": rule_id,
        "expected_state": expected_state,
        "observed_text": observed_text,
    })


def _check_happy_prince_scene_qa(script: Script, trace: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    states_by_scene = {s["scene_number"]: s for s in trace.get("scene_states", [])}
    for scene in script.scenes:
        state = states_by_scene.get(scene.scene_number, {}).get("after", {})
        prince = state.get("prince", {})
        swallow = state.get("swallow", {})
        asset_state = state.get("asset_state", {})
        observed = _scene_text(scene)
        scene_events = {event.get("type") for event in states_by_scene.get(scene.scene_number, {}).get("events", [])}
        prince_context = _has_any(observed, ("prince", "왕자", "statue", "동상", "AS_STATUE"))
        if prince.get("ruby") is False and prince_context and "remove_ruby" not in scene_events and _ruby_reappeared_on_prince(observed):
            _add_issue(issues, "Removed ruby reappeared", scene.scene_number, "happy_prince_ruby_removed", {"ruby": False}, observed)

        # FIX 2: Check attached_to_prince instead of just "present"
        # PASS: sapphire exists but attached_to_prince=false (transferred to swallow/recipient)
        # FAIL: sapphire attached_to_prince=true (restored to prince's eye)
        left_sapphire_asset = asset_state.get("left_sapphire", {})
        right_sapphire_asset = asset_state.get("right_sapphire", {})
        left_attached_to_prince = left_sapphire_asset.get("attached_to_prince", prince.get("left_sapphire") is not False)
        right_attached_to_prince = right_sapphire_asset.get("attached_to_prince", prince.get("right_sapphire") is not False)
        left_sapphire_removed = prince.get("left_sapphire") is False
        right_sapphire_removed = prince.get("right_sapphire") is False

        # FAIL only if sapphire was removed AND is now attached to prince again
        sapphire_restored_to_prince = (
            (left_sapphire_removed and left_attached_to_prince is True) or
            (right_sapphire_removed and right_attached_to_prince is True)
        )
        if sapphire_restored_to_prince and prince_context and not ({"remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence"} & scene_events):
            _add_issue(issues, "Removed sapphire reappeared on prince's eye", scene.scene_number, "happy_prince_sapphire_removed", {
                "left_sapphire_removed": left_sapphire_removed,
                "left_attached_to_prince": left_attached_to_prince,
                "right_sapphire_removed": right_sapphire_removed,
                "right_attached_to_prince": right_attached_to_prince,
            }, observed)

        if int(prince.get("gold_leaf_percent", 100)) <= 10 and _mentions_present(observed, FORBIDDEN_PRESENT_PATTERNS["full_gold"]):
            _add_issue(issues, "Stripped lead statue was restored to fully golden state", scene.scene_number, "happy_prince_gold_restored", {"gold_leaf_percent": prince.get("gold_leaf_percent")}, observed)
        if swallow.get("alive") is False and _mentions_present(observed, FORBIDDEN_PRESENT_PATTERNS["alive_swallow"]) and not _is_spiritual_scene(observed):
            _add_issue(issues, "Dead swallow appeared alive again", scene.scene_number, "happy_prince_swallow_death", {"swallow_alive": False}, observed)
        relationship = state.get("relationship_state", {}).get("prince_swallow", {}) if isinstance(state.get("relationship_state"), dict) else {}
        relationship_drift_markers = ("멀리", "상관없", "낯선", "indifferent", "far away", "unrelated", "stranger")
        if relationship.get("swallow_committed_to_prince") is True and _has_any(observed, relationship_drift_markers) and not _is_spiritual_scene(observed):
            _add_issue(issues, "Committed swallow relationship was depicted as distant or unrelated", scene.scene_number, "happy_prince_relationship_committed_drift", {"swallow_committed_to_prince": True, "bond": relationship.get("bond")}, observed)
        if int(relationship.get("trust_level", 0) or 0) >= 90 and relationship.get("bond") in ("devoted_friend", "sacrificial_love") and _has_any(observed, ("낯선", "unrelated", "stranger", "no bond", "emotionally disconnected")):
            _add_issue(issues, "Deep prince-swallow bond was depicted as disconnected", scene.scene_number, "happy_prince_relationship_bond_drift", {"trust_level": relationship.get("trust_level"), "bond": relationship.get("bond")}, observed)
    return issues


def _check_generic_scene_qa(script: Script, trace: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    states_by_scene = {s["scene_number"]: s for s in trace.get("scene_states", [])}
    for scene in script.scenes:
        state = states_by_scene.get(scene.scene_number, {}).get("after", {})
        objects = state.get("objects", {})
        observed = _scene_text(scene)
        for key, aliases in GENERIC_OBJECTS.items():
            # A removed object mentioned as present again is a *candidate* break.
            # Whether it is a real contradiction (magic apple resurrected) or a
            # natural recurrence (a consumable eaten/offered) is decided by the LLM
            # judge in *_report_async, which reads the surrounding scene text.
            if objects.get(key, {}).get("present") is False and _mentions_present(observed, aliases):
                _add_issue(issues, f"Removed object reappeared: {key}", scene.scene_number, "generic_removed_object_reappeared", {key: {"present": False}}, observed)
    return issues


def _collect_candidate_issues(script: Script, trace: dict[str, Any]) -> list[dict[str, Any]]:
    """Run the heuristic rules and return raw candidate issues (pre-judgement)."""
    if trace.get("ruleset") == HAPPY_PRINCE_RULESET:
        return _check_happy_prince_scene_qa(script, trace)
    return _check_generic_scene_qa(script, trace)


def _shape_report(script: Script, trace: dict[str, Any], issues: list[dict[str, Any]], *, judge: dict[str, Any] | None = None) -> dict[str, Any]:
    report = {
        "status": "FAIL" if issues else "PASS",
        "ruleset": trace.get("ruleset"),
        "issues": issues,
        "scene_states": trace.get("scene_states", []),
        "scene_state_ledger": build_scene_state_ledger(trace),
        "summary": {
            "total_scenes": len(script.scenes),
            "issue_count": len(issues),
            "final_state": trace.get("final_state", {}),
        },
    }
    if judge is not None:
        report["judge"] = judge
    return report


def build_story_continuity_qa_report(script: Script, trace: dict[str, Any]) -> dict[str, Any]:
    """Heuristic-only report (no LLM). Every flagged candidate is treated as real.

    Kept for callers/tests that want the raw heuristic verdict. Production runs
    should prefer ``build_story_continuity_qa_report_async``, which asks the LLM
    judge to discard false positives before deciding to fail a job.
    """
    return _shape_report(script, trace, _collect_candidate_issues(script, trace))


def _scene_by_number(script: Script) -> dict[int, Any]:
    return {int(getattr(s, "scene_number", 0) or 0): s for s in script.scenes}


def _story_block(script: Script) -> str:
    lines = []
    for scene in script.scenes:
        n = int(getattr(scene, "scene_number", 0) or 0)
        narration = _strip_markdown(getattr(scene, "narration", "") or "").strip()
        visual = _extract_visual_state(getattr(scene, "image_prompt", "") or "").strip()
        lines.append(f"[Scene {n}] narration: {narration}" + (f" | visual_state: {visual}" if visual else ""))
    return "\n".join(lines)


def _build_judge_messages(script: Script, candidate_hints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Construct the judge prompt: the FULL story, plus heuristic hints (optional).

    Option A design: the LLM is the *primary detector*, not just a filter. It reads
    every scene and finds real continuity contradictions on its own, so it catches
    breaks the keyword heuristic misses entirely (false negatives). The heuristic
    hints are passed only as a non-binding checklist — the model may confirm,
    dismiss, or ignore them and add its own findings. It returns each real break
    as {scene, reason}.
    """
    story_block = _story_block(script)
    if candidate_hints:
        hint_block = "\n".join(
            f'- scene {c.get("scene_number")}: {c.get("reason")}' for c in candidate_hints
        )
        hint_section = (
            "\nA keyword pre-scanner flagged these as POSSIBLE issues. They are only "
            "hints — many are false positives. Judge them on the story's actual "
            "meaning, and do not limit yourself to this list:\n" + hint_block + "\n"
        )
    else:
        hint_section = ""

    system = (
        "You are a story-continuity checker for short-form animated stories. Read "
        "the FULL story and find GENUINE continuity contradictions — states that are "
        "physically or logically impossible given earlier scenes.\n\n"
        "⛔ A change by itself is NEVER a contradiction. An object being removed, "
        "given away, lost, or destroyed, and a character dying, are normal STORY "
        "EVENTS, not errors — do NOT report them. A contradiction exists ONLY when a "
        "LATER scene shows the physically impossible REVERSAL of that event with no "
        "in-story justification. So 'the ruby is removed' is fine on its own; it "
        "becomes a contradiction ONLY if a later scene shows the ruby back on the "
        "prince for no reason. You must be able to name BOTH scenes: the one that "
        "removed/killed, AND the later one that impossibly undoes it.\n\n"
        "A REAL contradiction includes: a dead character shown alive again in a "
        "LATER scene with no spiritual/flashback/dream framing; a unique object "
        "permanently given away or destroyed that REAPPEARS with its original owner "
        "for no reason in a later scene; a consumed/removed object magically "
        "restored with no in-story cause; an established trait (hair color, missing "
        "eye) silently reverting in a later scene.\n\n"
        "NOT a contradiction (do NOT report): a consumable or renewable object "
        "recurring naturally (an apple offered in one scene and eaten in a later "
        "scene; fruit, leaves, food, water); an object merely mentioned again "
        "without being restored to a prior owner; anything inside a flashback, "
        "dream, memory, or spiritual/heaven scene; normal emotional or plot "
        "progression; a restoration that the story explicitly justifies (a spell, a "
        "miracle, a time skip that is narrated).\n\n"
        "⚠️ A character's MENTAL state — memory, recognition, knowledge, emotion, "
        "belief, mood — is NOT a physical object and changes naturally. Do NOT flag "
        "it as a contradiction. In particular, SELECTIVE or PARTIAL memory is real "
        "and expected: a person with dementia/amnesia/trauma can forget a recent "
        "person (their present-day son) yet still recognize an old memory (a "
        "childhood sibling in an old photo) — this is poignant realism, NOT a "
        "contradiction. Remembering one thing while forgetting another, recognizing "
        "someone in one scene but not another, changing one's mind, or an emotional "
        "shift are all normal human continuity, never a 'memory-capability' error. "
        "Only flag PHYSICAL/FACTUAL impossibilities (a dead body alive again, a "
        "destroyed object whole again), never psychological or cognitive changes.\n\n"
        "Only judge what the scenes ACTUALLY show. Do NOT speculate about what "
        "MIGHT happen later or hypothesize a future contradiction. ⛔ If your reason "
        "contains the word 'if', 'would', 'might', 'could', or 'later' as a "
        "hypothesis (e.g. 'IF the ruby reappears later it WOULD contradict...'), it "
        "is NOT a real contradiction — do NOT report it. A contradiction requires "
        "TWO actual scenes that directly conflict: scene A establishes a state and "
        "scene B shows the physically impossible opposite. One scene alone can NEVER "
        "be a contradiction. An object removed and simply never mentioned again is "
        "NOT a contradiction. Report ONLY conflicts you can point to in two "
        "specific, already-written scenes.\n\n"
        "Be conservative: only report a break you are confident is a true PHYSICAL "
        "contradiction that is ACTUALLY PRESENT in the given scenes, because "
        "reporting one stops the video from being produced and wastes the paid "
        "generation that already ran.\n\n"
        "Respond with STRICT JSON only, no prose: "
        '{"issues": [{"scene": <int>, "reason": "<short explanation>"}]}. '
        'If the story is continuous, return {"issues": []}.'
    )
    user = (
        f"FULL STORY:\n{story_block}\n"
        f"{hint_section}\n"
        'Return JSON: {"issues": [{"scene": <int>, "reason": "<why it contradicts an earlier scene>"}]}.'
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _parse_judge_issues(raw: str, valid_scene_numbers: set[int]) -> list[dict[str, Any]] | None:
    """Parse the judge's JSON into a list of {scene_number, reason} issues.

    Returns None when the response cannot be understood — the caller then fails
    open (falls back to the heuristic verdict) rather than trusting a malformed
    reply. An empty list is a valid, understood "no contradictions" verdict.
    """
    text = (raw or "").strip()
    if not text:
        return None
    # Tolerate models that wrap JSON in ```json fences or extra prose.
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start:end + 1]
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or "issues" not in data:
        return None
    raw_issues = data.get("issues")
    if not isinstance(raw_issues, (list, tuple)):
        return None
    issues: list[dict[str, Any]] = []
    for item in raw_issues:
        if not isinstance(item, dict):
            continue
        try:
            scene_number = int(item.get("scene"))
        except (TypeError, ValueError):
            continue
        # Ignore hallucinated scene numbers that aren't in the story.
        if valid_scene_numbers and scene_number not in valid_scene_numbers:
            continue
        reason = str(item.get("reason") or "Story continuity contradiction").strip()
        issues.append({"scene_number": scene_number, "reason": reason})
    return issues


async def judge_continuity_issues_async(
    script: Script,
    candidate_hints: list[dict[str, Any]],
    ai_client: Any,
    *,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Let the LLM scan the whole story and report genuine contradictions.

    The heuristic ``candidate_hints`` are passed as a non-binding checklist; the
    model is the primary detector, so it finds breaks the heuristic misses and
    dismisses false positives it flags. Fails OPEN: if the LLM is unreachable or
    its reply is unparseable, the caller keeps the heuristic verdict so a job is
    never killed *because* the judge itself failed. Returns
    {"issues": [...], "judged": bool, "reason": str}.
    """
    if ai_client is None:
        return {"issues": None, "judged": False, "reason": "no_ai_client"}

    valid_scene_numbers = {int(getattr(s, "scene_number", 0) or 0) for s in script.scenes}
    messages = _build_judge_messages(script, candidate_hints)
    try:
        response = await ai_client.chat(
            role="continuity",
            messages=messages,
            job_id=job_id,
            temperature=0.0,
            max_tokens=600,
            response_format={"type": "json_object"},
        )
        issues = _parse_judge_issues(getattr(response, "text", "") or "", valid_scene_numbers)
    except Exception as exc:  # noqa: BLE001 — judge must never crash the pipeline
        logger.warning("Continuity judge unavailable; failing open (keeping heuristic verdict): %s", exc)
        return {"issues": None, "judged": False, "reason": "judge_error"}

    if issues is None:
        logger.warning("Continuity judge returned an unparseable verdict; failing open (keeping heuristic verdict).")
        return {"issues": None, "judged": False, "reason": "unparseable_verdict"}

    return {"issues": issues, "judged": True, "reason": "ok"}


def _shape_judge_issue(script_by_scene: dict[int, Any], issue: dict[str, Any]) -> dict[str, Any]:
    scene_number = int(issue.get("scene_number") or 0)
    scene = script_by_scene.get(scene_number)
    observed = _scene_text(scene) if scene is not None else ""
    return {
        "status": "FAIL",
        "reason": issue.get("reason") or "Story continuity contradiction",
        "scene_number": scene_number,
        "rule_id": "llm_continuity_contradiction",
        "expected_state": {},
        "observed_text": observed,
    }


async def build_story_continuity_qa_report_async(
    script: Script,
    trace: dict[str, Any],
    ai_client: Any = None,
    *,
    job_id: str | None = None,
) -> dict[str, Any]:
    """LLM-judged continuity report (Option A: LLM is the primary detector).

    The LLM reads the full story and reports genuine contradictions directly, so
    it catches breaks the keyword heuristic misses AND ignores the false positives
    it raises. Heuristic candidates are passed only as non-binding hints. Fails
    OPEN on the judge: if the LLM is unavailable or replies unparseably, the report
    degrades to the raw heuristic verdict rather than crashing or silently passing.
    """
    heuristic_candidates = _collect_candidate_issues(script, trace)

    verdict = await judge_continuity_issues_async(script, heuristic_candidates, ai_client, job_id=job_id)

    if not verdict.get("judged"):
        # Judge unavailable/unusable → fall back to the heuristic verdict so a real
        # break the heuristic *did* catch is still surfaced (fail-open, not fail-blind).
        return _shape_report(
            script, trace, heuristic_candidates,
            judge={"judged": False, "reason": verdict.get("reason"), "source": "heuristic_fallback",
                   "heuristic_candidate_count": len(heuristic_candidates)},
        )

    script_by_scene = _scene_by_number(script)
    issues = [_shape_judge_issue(script_by_scene, i) for i in verdict.get("issues", [])]
    logger.info(
        "Continuity judge verdict: %d genuine issue(s); heuristic had flagged %d candidate(s).",
        len(issues), len(heuristic_candidates),
    )
    return _shape_report(
        script, trace, issues,
        judge={"judged": True, "reason": "ok", "source": "llm",
               "heuristic_candidate_count": len(heuristic_candidates)},
    )


def validate_story_continuity_or_raise(script: Script, trace: dict[str, Any]) -> dict[str, Any]:
    report = build_story_continuity_qa_report(script, trace)
    if report["status"] != "PASS":
        raise StoryContinuityError(report["issues"])
    return report
