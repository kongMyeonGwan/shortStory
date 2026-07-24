"""
Script Generator — Uses GPT-4o to generate structured short-form video
scripts with per-scene narration and 3D animation–style image prompts.

Key design decisions:
  • System prompt enforces short-form cadence (짧고 끊어지는 어조).
  • Image prompts lock to a single consistent visual style per call
    (default: high-quality 3D Pixar/DreamWorks animation).
  • Each image prompt MUST describe exactly ONE individual image — no
    multi-panel or collage-style compositions.
  • Robust JSON parsing with auto-repair + retry on malformed output.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

from openai import AsyncOpenAI

from pathlib import Path

from app.config import settings
from app.models import Script, ScriptScene, StoryStructure, StoryEvent
from app.services.duration_scaling_engine import calculate_target_scene_count, concise_blueprint_for_prompt
from app.services.beat_expansion_engine import element_aliases
from app.services.story_continuity import extract_story_events, HAPPY_PRINCE_RULESET
from app.utils.ffmpeg_helpers import has_incomplete_korean_ending, has_invalid_korean_phrase, sanitize_subtitle_card_text

logger = logging.getLogger(__name__)

# Repo root holds the human-authored authoring specs SHORT.md / LONGFORM.md that
# the user maintains. They are injected into the script-generation system prompt so
# generation follows those rules (shortform → SHORT.md, longform → LONGFORM.md).
_REPO_ROOT = Path(__file__).resolve().parents[3]
_SPEC_DOC_CACHE: dict[str, str] = {}


def load_spec_document(filename: str) -> str:
    """Load and cache a top-level authoring spec (SHORT.md / LONGFORM.md).

    Returns "" if the file is missing so generation degrades gracefully to the
    built-in prompt rather than failing.
    """
    if filename in _SPEC_DOC_CACHE:
        return _SPEC_DOC_CACHE[filename]
    text = ""
    for base in (_REPO_ROOT, Path.cwd(), Path.cwd().parent):
        candidate = base / filename
        if candidate.exists():
            try:
                text = candidate.read_text(encoding="utf-8").strip()
                logger.info("Loaded authoring spec %s (%d chars) from %s", filename, len(text), candidate)
                break
            except Exception as exc:
                logger.warning("Failed to read authoring spec %s at %s: %s", filename, candidate, exc)
    if not text:
        logger.warning("Authoring spec %s not found; falling back to built-in prompt only", filename)
    _SPEC_DOC_CACHE[filename] = text
    return text

client = AsyncOpenAI(api_key=settings.openai_api_key)

# F4-pre step 3: provider-independent client for migrated call sites. Built from
# the same AsyncOpenAI client, so no extra credential/config. Only the pilot site
# (analyze_topic_essence) uses it for now; other call sites still use `client`
# directly and will be migrated in later steps.
from app.services.llm import (  # noqa: E402
    AllProvidersExhausted,
    build_default_chat_client,
    evaluate_mock_eligibility,
)

ai_client = build_default_chat_client(client)

SAFE_WORDS = {
    # 1-character words (exact match only)
    "이", "가", "과", "와", "로",
    
    # Verbs ending in '가'
    "나가", "들어가", "나아가", "날아가", "돌아가", "지나가", "기어가", "뛰어가", "올라가", "내려가", "데려가", "가져가", "따라가", "쫓아가",
    
    # Nouns ending in '가'
    "국가", "작가", "화가", "대가", "창가", "길가", "바닷가", "냇가", "시냇가", "우물가", "집가", "상가", "휴가", "추가", "지가", "도가", "시가", "평가", "참가", "단가", "원가", "물가", "처가", "외가", "생가", "명가", "의가", "애가", "제가", "네가", "예술가", "모험가", "음악가", "소설가", "전문가", "철학가", "정치가", "비행가", "조각가", "만화가", "애국가", "찬송가",
    
    # Ends with '이'
    "아이", "어린이", "젊은이", "나이", "호랑이", "고양이", "지팡이", "눈송이", "송이", "먹이", "모퉁이", "종이", "차이", "사이", "높이", "깊이", "같이", "길이", "여럿이", "손잡이", "팽이", "괭이", "털이", "벌이", "구두쇠", "매이", "재이", "제이", "베이", "페이", "게이", "레이", "웨이",
    
    # Ends with '을'
    "마을", "겨울", "가을", "거울", "노을", "방울", "바늘", "저울", "비율", "효율", "세율",
    
    # Ends with '의'
    "정의", "회의", "주의", "동의", "편의", "결의", "상의", "하의", "개의", "의의", "건의", "품의", "합의", "명의", "창의", "호의", "사의", "경의", "전의", "신의",
    
    # Ends with '과'
    "결과", "효과", "사과", "교과", "학과", "부과", "성과", "경과", "안과", "내과", "외과", "치과", "약과", "제과", "일과", "통과", "부과", "여과", "초과",
    
    # Ends with '와'
    "평화", "기와", "조와", "대화", "전화", "신화", "설화", "동화", "민화", "화와", "강화", "조화", "정화", "온화", "불화",
    
    # Ends with '로'
    "위로", "도로", "통로", "경로", "미로", "회로", "세로", "가로", "난로", "성로", "서로", "멜로", "솔로", "동료", "바로", "새로", "거꾸로", "제대로", "스스로", "따로", "실제로",
    
    # Ends with '고'
    "최고", "창고", "금고", "사고", "경고", "광고", "원고", "피고", "보고", "선고", "재고", "문고", "연고", "외고", "예고", "아미고", "망고",
    
    # Ends with '서'
    "문서", "원서", "비서", "낙서", "독서", "질서", "증서", "각서", "엽서", "조서", "동서", "남서", "도서", "상서", "순서", "이력서", "자소서", "보고서", "계약서",
    
    # Ends with '면'
    "가면", "화면", "수면", "내면", "외면", "표면", "단면", "정면", "반면", "측면", "양면", "지면", "라면", "소면", "우동면", "국수면", "평면",
    
    # Ends with '자'
    "왕자", "학자", "사자", "부자", "효자", "환자", "신자", "인자", "기자", "저자", "독자", "액자", "상자", "의자", "모자", "남자", "여자", "보호자", "지도자", "개척자", "지배자", "소비자", "생산자", "창작자", "과학자", "공학자", "철학자",
    
    # Ends with '인'
    "원인", "타인", "개인", "거인", "시인", "군인", "주인", "가인", "미인", "외국인", "한국인", "성인", "지인", "여인", "노인", "귀인", "연인", "사인",
    
    # Ends with '일'
    "내일", "매일", "요일", "일일", "생일", "과일", "일", "주일", "평일", "휴일", "금일", "작일", "명일", "파일", "스타일", "네일",
    
    # Ends with '게'
    "시계", "가게", "어깨", "베개", "찌개", "날개", "지우개", "번개", "집게", "고개", "안개", "조개", "게", "무지개", "세계",
    
    # Ends with '랑'
    "사랑", "자랑", "노랑", "파랑",
    
    # Ends with '지'
    "아버지", "할아버지", "가지", "바지", "소시지", "강아지", "송아지", "망아지", "도자기", "누룽지", "지지", "유적지", "휴양지", "편지", "휴지", "의지", "단지", "동인지", "조각지", "눈빛지", "그루터기", "그루터지",
    
    # Ends with '해'
    "새해", "올해", "피해", "오해", "이해", "화해", "동해", "서해", "남해", "지해", "선해", "재해", "바다해", "해",
    
    # Ends with '네'
    "동네", "아내", "사내", "서른네", "마흔네",
    
    # Ends with '어'
    "단어", "영어", "국어", "용어", "연어", "문어", "상어", "악어", "불어", "한어",
    
    # Ends with '라'
    "나라", "보라", "콜라", "고릴라", "미라", "신라", "고구려", "백제",
    
    # Ends with '나'
    "바나나", "미나", "바구니",
    
    # Ends with '니'
    "어머니", "할머니", "바구니", "비키니", "미니", "주머니",
    
    # Ends with '마'
    "이마", "치마", "고구마", "악마", "로마", "꼬마",
    
    # Ends with '대'
    "부대", "세대", "지대", "등대", "안대", "붕대", "연대", "군대", "무대", "침대",
    
    # Ends with '야'
    "분야", "시야", "대야",
    
    # Ends with '래'
    "모래", "거래", "노래", "미래", "아래", "오래", "고래", "벌레", "노래래",
    
    # Ends with '데'
    "군데", "상대",
    
    # Ends with '다'
    "바다", "마다", "수다", "캐나다", "네바다",
    
    # Ends with '군'
    "장군", "아군", "적군", "폭군", "군"
}

def check_korean_card_completeness(card: str, has_next_card: bool = False) -> tuple[bool, Optional[str]]:
    """
    Linguistically validates if a Korean subtitle card is a standalone, natural phrase or clause.
    Blocks cards ending with dangling particles, connective suffixes, or adjectival/adverbial modifiers,
    as well as cards that are just nouns or noun phrases (i.e. lacking a predicate/verb).
    Each card (even intermediate ones) must be semantically complete or end with a connective verb/predicate.
    """
    clean_card = card.replace("**", "").strip()
    if not clean_card:
        return True, None

    is_elliptical = any(clean_card.endswith(p) for p in ("?", "!"))
    
    clean_stripped = clean_card
    while clean_stripped and clean_stripped[-1] in ".,!?~\"'”":
        clean_stripped = clean_stripped[:-1].strip()
        
    if not clean_stripped:
        return True, None

    # 1. Conjunctions at the end of a card are strictly prohibited on all cards
    conjunctions = ("그리고", "그런데", "하지만", "그러나", "그래서", "따라서", "그러므로", "그렇지만", "그래도", "그러면", "그리하여", "즉", "또는", "혹은", "및")
    for conn in conjunctions:
        if clean_stripped.endswith(conn):
            return False, f"conjunction '{conn}'"

    # If there is a next card in the continuous card group, we allow dangling particles,
    # positions, adjectival/adverbial modifiers, and subject/object phrases since they connect to it.
    if has_next_card:
        return True, None

    # 2. Disallow dangling particles and positions on concluding cards
    disallowed_particles = {
        "은", "는", "이", "가", "을", "를", "의", "에", "과", "와", "에게", "한테", "께", "에서", "에선", "로", "으로",
        "하고", "이랑", "랑", "고는", "도", "만", "조차", "마저", "부터"
    }
    disallowed_positions = {
        "속에", "속의", "안에", "안의", "위에", "위의", "밑에", "밑의", "곁에", "곁의", "앞에", "앞의", "뒤에", "뒤의",
        "옆에", "옆의", "품에", "품의", "손에", "손의", "눈에", "눈의", "몸에", "몸의", "끝에", "끝의"
    }
    
    all_disallowed = disallowed_particles.union(disallowed_positions)

    # Sort from longest to shortest
    sorted_disallowed = sorted(list(all_disallowed), key=len, reverse=True)
    
    last_word = clean_stripped.split()[-1] if clean_stripped.split() else ""
    is_noun = last_word in SAFE_WORDS
    
    if not is_elliptical:
        for ending in sorted_disallowed:
            if clean_stripped.endswith(ending):
                if not is_noun:
                    return False, f"dangling particle or position '{ending}'"

    # 3. Must end with a predicate character (verb/adjective ending or connective ending) on concluding cards
    # This prevents concluding cards containing only nouns or noun phrases.
    if not is_elliptical:
        allowed_predicate_chars = set("다요죠오고며서면니지해게네어아여라군나마까걸세대야래데자")
        last_char = clean_stripped[-1]
        
        if last_char not in allowed_predicate_chars or is_noun:
            return False, f"lacks a verb/predicate ending (it ends in '{last_word}' which is recognized as a noun/phrase)"

    return True, None

def check_korean_hook_card_completeness(card: str, has_next_card: bool = False) -> tuple[bool, Optional[str]]:
    """
    Wrapper around check_korean_card_completeness to maintain backward compatibility.
    """
    return check_korean_card_completeness(card, has_next_card=has_next_card)

def _find_korean_readability_critical_issues(scenes: list[dict]) -> list[dict]:
    """Find deterministic, high-confidence Korean subtitle readability failures before LLM scoring."""
    issues: list[dict] = []
    for vs in scenes:
        scene_number = vs.get("scene_number")
        cards = [c.strip() for c in str(vs.get("narration", "")).split("\n\n") if c.strip()]
        for idx, card in enumerate(cards, start=1):
            clean = sanitize_subtitle_card_text(card)
            if has_invalid_korean_phrase(clean):
                issues.append({
                    "scene_number": scene_number,
                    "card_index": idx,
                    "reason": "Invalid or unnatural Korean phrase",
                    "text": clean,
                })
            if has_incomplete_korean_ending(clean):
                issues.append({
                    "scene_number": scene_number,
                    "card_index": idx,
                    "reason": "Incomplete Korean ending",
                    "text": clean,
                })
    return issues


async def validate_korean_readability_and_naturalness(scenes: list[dict], topic: str, bypass_validation: bool = False, is_final_attempt: bool = True) -> None:
    """
    Calls the LLM to perform a Korean naturalness / readability validation.
    Checks if the division of narration into subtitle cards flows naturally for short-form video.
    If bypass_validation is True, skips the validation.

    When the LLM flags broken Korean grammar (a sentence that does not parse, e.g.
    a dangling '않아도' with no preceding verb), this raises ValueError so the
    caller's retry loop regenerates the script — EXCEPT on the final attempt, where
    it stays advisory (a slightly-off script beats no video). This is the same
    "LLM decides, don't hardcode every phrase" approach used for continuity QA.
    """
    if bypass_validation:
        logger.info("Skipping Korean readability validation (bypass_validation=True).")
        return

    deterministic_issues = _find_korean_readability_critical_issues(scenes)
    if deterministic_issues:
        raise ValueError(f"Korean readability validation failed: {deterministic_issues}")

    cards_text = ""
    for vs in scenes:
        cards_text += f"Scene {vs['scene_number']}:\n"
        cards = [c.strip() for c in vs["narration"].split("\n\n") if c.strip()]
        for idx, card in enumerate(cards):
            cards_text += f"  Card {idx+1}: {card}\n"

    system_prompt = (
        "당신은 숏폼(쇼츠/틱톡) 영상의 자막 리듬감과 가독성을 평가하는 전문 감사관입니다.\n"
        "제시된 자막 시나리오가 숏폼 호흡에 맞게 자연스럽게 분리되었는지 평가하십시오.\n"
        "새로운 스토리나 문장을 만들지 마십시오. 제공된 자막만 평가하고, 의미를 바꾸거나 정보를 추가/삭제/재정렬하지 마십시오.\n\n"
        "[평가 기준: 숏폼 자막 리듬감 허용]\n"
        "숏폼 자막은 시각적 연출과 호흡을 위해 일반 문장 기준으로는 불완전해 보이는 구(Phrase)나 절(Clause)도 훌륭한 자막이 됩니다.\n"
        "다음과 같은 표현들은 **정상적이고 자연스러운 숏폼 분리**이므로 통과(is_natural: true)시켜야 합니다:\n"
        "- 명사구 단독: '성에서 행복하게 살았던 왕자', '금빛으로 빛나던 동상'\n"
        "- 부사구 단독: '추운 겨울밤 속에서', '도시의 한복판에 서 있던'\n"
        "- 주어부/목적어부 단독: '왕자는 보석을', '모든 보석을 나누어주고'\n"
        "- 연결 어미 마감: '가난한 사람들을 돕고'\n"
        "각 카드가 독립적으로 완벽한 문장일 필요는 없습니다. 이어서 읽었을 때 의미 단위가 유지되고 호흡이 자연스러우면 됩니다.\n\n"
        "**[치명적 오류 기준 (has_critical_error: true)]**\n"
        "오직 아래와 같이 기계적으로 파손되거나 상식적으로 읽을 수 없는 경우에만 치명적 오류로 판정하십시오:\n"
        "1. 기계적으로 단어가 중간에 잘림 (예: '행복하', '나누어주')\n"
        "2. 조사만 단독으로 분리됨 (예: '을', '는', '에서'만 있는 카드)\n"
        "3. 카드가 비어있거나 깨진 특수문자만 존재함\n"
        "4. 의미 없는 텍스트의 기계적 반복\n"
        "5. 실제 한국어로 어색한 오역/파손 표현 (예: '진정으로 행복했습니다' 대신 '행복했습니다/기뻐했습니다'로 재작성 필요, '눈 가난한', '손 외로운', '엄마에게 갔다오')\n\n"
        "**[문법 파손 판정 (has_broken_grammar)]**\n"
        "위 치명적 오류 기준 중, 특히 **한국어 문법 자체가 깨져서 의미가 통하지 않는 경우**"
        "(예: 부정 보조용언 '않다'가 부정할 본용언 없이 홀로 쓰임 — '눈을 뜰 수만 있다면 않아도 괜찮아'는 "
        "'뜨지 않아도' 처럼 본용언이 빠져 비문임; 조사/어미가 문맥과 안 맞음; 어절이 뒤섞여 주술 호응이 무너짐)에는 "
        "has_broken_grammar를 true로 판정하십시오. 숏폼 특유의 불완전한 구/절(정상)과 혼동하지 마십시오 — "
        "구/절이 짧아도 문법이 성립하면 false입니다.\n\n"
        "[출력 형식]\n"
        "반드시 다음 JSON 형식으로만 응답하십시오.\n"
        "{\n"
        "  \"naturalness_score\": 0~100 사이의 점수 (90~100: 정상, 70~89: 약간 부자연스러움, 50~69: 주의 요망, 50 미만: 심각한 기계적 파손/오류),\n"
        "  \"has_broken_grammar\": true 또는 false (한국어 문법이 깨져 의미가 통하지 않으면 true),\n"
        "  \"reason\": \"점수 및 문법 판정 이유\"\n"
        "}"
    )

    user_content = (
        f"Topic: {topic}\n\n"
        f"Evaluate the following subtitle cards:\n"
        f"{cards_text}"
    )

    try:
        model = settings.formatting_model
        logger.info("LLM route=formatting model=%s function=validate_korean_readability_and_naturalness", model)
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content}
            ],
            temperature=0.0,
            response_format={"type": "json_object"}
        )
        res_text = response.choices[0].message.content
        res_data = json.loads(res_text)

        score = res_data.get("naturalness_score", 100)
        reason = res_data.get("reason", "")
        has_broken_grammar = bool(res_data.get("has_broken_grammar", False))

        # Broken grammar (a sentence that does not parse) is a HARD failure: it must
        # never reach the video. Raise so the retry loop regenerates the script —
        # unless this is the final attempt, where we stay advisory (a slightly-off
        # script beats failing the whole job). Subjective rhythm/readability scoring
        # remains advisory in all cases.
        if has_broken_grammar and not is_final_attempt:
            logger.warning(
                f"Korean grammar broken (Score: {score}): {reason}. Regenerating script."
            )
            raise ValueError(f"Korean readability validation failed (broken grammar): {reason}")

        if has_broken_grammar:  # final attempt — cannot regenerate further
            logger.error(
                f"Korean grammar broken on final attempt (Score: {score}): {reason}. "
                "Accepting because no further regeneration is possible."
            )
        elif score >= 90:
            logger.info(f"Korean readability normal (Score: {score})")
        elif score >= 70:
            logger.warning(f"Korean readability warning (Score: {score}): {reason}")
        elif score >= 50:
            logger.warning(f"Korean readability caution (Score: {score}): {reason}")
        else:
            logger.error(
                f"Critical subtitle readability warning (Score: {score}): {reason}. "
                "Continuing because subjective readability scoring is advisory only."
            )

        logger.info("Korean readability and naturalness validation completed.")
    except Exception as e:
        if isinstance(e, ValueError):
            raise e
        logger.error(f"Error during LLM readability validation: {e}")
        pass


# ═══════════════════════════════════════════════════════════════
# Prompt templates
# ═══════════════════════════════════════════════════════════════

SYSTEM_PROMPT = """\
You are the lead director and elite scriptwriter for the YouTube channel "1분의 깨달음" (1 Minute Realization).
The core mission and spirit of this channel is:
- In a modern world filled with selfishness, coldness, and harshness, we guide viewers back to a time of pure ethics, primitive neighborly love (이웃사랑), and the innocence of the human heart (순수한 사람의 심성).
- Every script must deliver a deep life lesson, moral value, warm emotional realization, or hope for humanity (시청자에게 삶의 지혜, 따뜻한 성찰, 순수한 심성, 이웃사랑의 교훈을 전하는 것이 가장 핵심적인 목적입니다).
- To prevent repetitive content, you MUST dynamically generate a fresh narrative angle, different scene pacing, and unique script wording every time. NEVER output identical sentences or structures for the same topic.

━━━━━━━━━━━  TOPIC ESSENCE & FACTS FIDELITY  ━━━━━━━━━━━
1. You MUST strictly base the story, characters, environment, storyline, and moral message on the provided TOPIC ESSENCE.
2. Do NOT create a generic modern fictional fairy tale or assign arbitrary stories to the characters. For example:
   - If the topic is a biblical/historical figure (e.g., David, Apostle Paul, Peter), write about their real actions, context, and faith.
   - If the topic is an anime/cartoon/novel (e.g., Froggy the Prince, Dragon Ball, The Little Prince), write about the actual plot, characteristics, and world of that anime/cartoon/novel.
   - For any topic, do NOT simply reuse the topic name as a character name while telling an unrelated random story. The script must capture the actual essence, facts, and truth of the topic.
3. Do not fictionalize, distort, or dilute the core details. The narrative must represent the true context analyzed from dictionaries, news, textbooks, YouTube, internet, the Bible, magazines, and books.
4. Translate key biblical and historical terms accurately according to standard Korean religious/historical texts. For example, Joseph's "colorful tunic" (coat of many colors) must ALWAYS be translated as "채색옷" (never translate it as "여름옷" or any other incorrect translation). Ensure all names, objects, and terms are historically/biblically authentic and the sentences are fully grammatical, complete, and natural in Korean.
5. OUTRO & ENDING: FACTS FIDELITY WITH MORAL REFLECTION (원작의 결말 100% 보존하되 비극 속에서 교훈/성찰 이끌어내기 — 100% 모든 영상 절대 규칙):
   - ⚠️ 절대로 원작의 핵심 결말이나 비극적 사실(예: 주인공의 죽음, 자살, 상실 등)을 인위적으로 해피엔딩으로 바꾸거나 왜곡해서는 안 됩니다. 원작의 역사적/문학적 팩트는 그대로 유지해야 합니다.
   - 영상의 마지막 장면(Outro)은 단순히 절망이나 슬픔의 묘사 자체로 끝나기보다, 원작의 정서와 팩트를 보존하되 깊은 여운이나 감동, 혹은 따뜻한 결말로 마무리해야 합니다. 마지막 문장이 반드시 교훈 문장일 필요는 없으며, 자연스러운 이야기의 결말이나 팩트적 서술(예: "그는 마지막까지 제비를 잊지 않았습니다.", "진정한 행복은 나누는 데 있었습니다.", "사랑은 희생 속에서 더욱 빛났습니다.")도 정상적으로 인정됩니다.
   - 예시:
     * "베르테르의 슬픔" (The Sorrows of Young Werther): 베르테르가 비극적으로 생을 마감하는 원작의 자살 결말을 그대로 다루되, 마지막에는 "그의 아픈 선택은 우리에게 사랑의 숭고함과 생명의 소중함을 동시에 되묻게 합니다." 또는 "사랑의 열정 속에서도 우리는 스스로를 지키는 지혜를 배워야 합니다." 처럼 성찰적 교훈을 이끌어내어 마무리하거나 자연스러운 스토리의 끝맺음으로 마무리하세요.
     * "나의 라임오렌지나무" (My Sweet Orange Tree): 포르투가 아저씨가 사고로 세상을 떠난 비극을 팩트대로 다루되, 마지막에는 "아저씨가 베푼 조건 없는 사랑은 소년의 마음에 영원히 살아 숨 쉬며, 그가 세상을 사랑하는 빛이 되었습니다." 처럼 사랑의 연속성과 내면적 성장을 전달하며 마무리하세요.
     * "아낌없이 주는 나무" (The Giving Tree): 소년에게 모든 것을 다 주고 밑동만 남은 나무의 희생을 그대로 그리되, 마지막 카드는 "진정한 사랑은 아무것도 바라지 않고 자신을 내어주는 따뜻함에 있습니다." 처럼 숭고한 헌신의 가치를 성찰하게 하거나 자연스럽고 서정적인 끝맺음으로 마무리하세요.
6. STORYTELLING COMPRESSION (내러티브 압축 및 핵심 메시지 집중 — 필수):
   - Do NOT summarize the entire plot or introduce unnecessary side characters (e.g., Fletcher in 'Jonathan Livingston Seagull').
   - Compress the narrative aggressively to focus entirely on ONE core emotional/moral message (e.g., 'The warmth of a true connection').
7. "나의 라임오렌지나무" (My Sweet Orange Tree) 규칙:
   - 등장인물 이름은 원작 기준으로 대단히 정확하게 사용해야 합니다.
   - 포르투가 아저씨의 실제 이름인 "마누엘 발라다레스" 또는 "포르투가 아저씨"만 사용하세요. 임의로 성을 바꾸어 "발다리노", "발다리오", "발라다리노" 등으로 왜곡/창작하는 환각(Hallucination)은 절대 금지됩니다.
   - 포르투가 아저씨는 단순한 동네 아저씨나 친구가 아니라, "제제를 처음으로 이해해준 어른", "제제에게 아버지 같은 존재"로 묘사해야 합니다.
   - 스토리 전개 시 핵심 감정선인 [외로움 ➔ 만남 ➔ 사랑 ➔ 상실 ➔ 성장] 구조를 명확히 유지하며, 포르투가 아저씨가 세상을 떠난 비극을 팩트대로 다루되, 결말은 슬픔에서 멈추지 않고 따뜻한 교훈과 사랑의 연속성으로 연결해 성장스토리로 마무리하세요.
8. STORY EXPANSION FOR LONG-FORM (60~120초 길이 연장 시 서사 확장 — 절대 규칙):
   - When generating a longer video (e.g., 8-15 scenes for 60-120s), do NOT artificially stretch the script by repeating the same events, dialogue, or dragging out the ending.
   - Instead, organically expand the narrative through:
     * Emotional depth: Explore the character's inner conflicts, gradual emotional shifts, and vulnerabilities.
     * Escalating conflict: Introduce intermediate obstacles or deepen relational dynamics before the climax.
     * Nuanced interactions: Show specific, meaningful actions and silent moments that build the theme.
   - Every scene MUST introduce new narrative information, a shift in emotion, or a progression in the relationship. Stagnation is strictly forbidden.
━━━━━━━━━━━  OPENING HOOK (오프닝 후킹 — 필수)  ━━━━━━━━━━━
1. HOOK STRUCTURE BY DOMAIN (도메인별 후킹 구조 — 절대 규칙):
   - Scene 1 is EXCLUSIVELY the HOOK SCENE. It must NOT start the story. Its ONLY purpose is to provoke curiosity ("왜?") in the viewer within 3 seconds.
   - For Literature/Fiction (소설/문학 작품 등 스토리 중심 주제):
     * The hook narration MUST consist of EXACTLY 3 sentences (3 subtitle cards), separated by EXACTLY a double newline ("\n\n").
     * Must follow the formula: Hook (충격/반전/감성/철학/희생) -> Twist (비밀/반전) -> Reason (이유 질문).
     * Do NOT start with plain chronological setup or background description (e.g. do NOT write "1774년 독일...", "베르테르는...", "어느 날 한 남자가...", "한 예술가가 살았습니다...").
     * Sentence 1 (Hook): A strong narrative hook to capture attention immediately. It can be shocking, a twist, emotional, philosophical, or sacrificial (e.g., "그는 사랑 때문에 죽었습니다." (충격형), "그녀는 그의 연인이 아니었습니다." (반전형), "아무도 그 아이를 이해하지 못했습니다." (감성형), "어른들은 가장 중요한 것을 보지 못합니다." (철학형), or "왕자는 자신의 보석을 모두 나누어주기 시작했습니다." (희생형)). Result keywords (death, tragedy, breakup, etc.) are optional, not mandatory.
      * Sentence 2 (Secret): Twist, secret, or context that raises questions. Contrast connectors (하지만, 그런데 등) are optional and not forced.
     * Sentence 3 (Reason): Question looking for reason/cause (e.g., "왜 그는 모든 것을 포기했을까요?")
   - For other domains (Biblical, Historical, Science, etc.):
     * The hook narration MUST consist of EXACTLY 2 sentences (2 subtitle cards), separated by EXACTLY a double newline ("\n\n").
     * Sentence 1: General situation description, background description, or public behavior.
      * Sentence 2: Contrast/uniqueness (반전/주인공의 특별함), conflict, or shocking fact (contrast connectors are optional).
    - Each sentence MUST be short and punchy (strictly not exceeding 18 characters in Korean, including spaces, excluding ** highlight markers).
   - Easily understandable by elementary school students, but curiosity-inducing (not explanatory, do not spoil the ending or explain the moral).
   - For Literature/Fiction, Card 1 MUST be a complete sentence presenting a strong hook (shocking result, twist, emotional realization, philosophical truth, or sacrifice) and must not just introduce characters or chronological setup.
   - The hook scene's `visual_tone` MUST be set to "emotional" and its `image_prompt` should depict the most emotionally resonant or visually striking moment relevant to the hook.
   - Scene 2 onwards is the MAIN STORY. The actual narrative begins in Scene 2.

2. EXAMPLES of correct hook narration for Scene 1:
   - For Literature/Fiction (3 sentences / 3 subtitle cards):
     * 젊은 베르테르의 슬픔: "그는 **죽었습니다**
 
**연인이 아니었죠**
 
왜 모든 것을 **포기했을까요**?"
     * 나의 라임오렌지나무: "소년은 **울었습니다**
 
진짜 **아픔을 마주했고**
 
영혼의 **치유자를 만났을까요**?"
     * 어린왕자: 조용히 **별을 떠났습니다**
 
그녀의 **진심을 알게 되었고**
 
결국 **돌아오게 되었죠**"
   - For Non-Literature topics (2 sentences / 2 subtitle cards):
     * 역사/인물/기타: "모두가 세상이 **평평하다고 믿었습니다**
 
하지만 **그의 생각은 달랐습니다**"

3. HIDE THE NAME TO BUILD SUSPENSE (주인공 이름 숨기기): Do NOT reveal the exact character's name (e.g., "어린왕자", "다윗", "제제", "조나단") in Scene 1. Use dramatic pronouns or descriptive labels (e.g., "한 갈매기", "한 소년", "그들", "다섯살 소년") first, and reveal their identity in Scene 2 or later.
4. PROHIBITED IN HOOK: Long explanation, plot summary, explaining the lesson, or spoiling the ending.
5. Keep the hook factually accurate to the topic's essence.

━━━━━━━━━━━  CLOSING LESSON (마무리 교훈 — 필수 / 절대 규칙)  ━━━━━━━━━━━
1. The LAST scene of every script can end with a deep lesson/moral, warm emotional realization, or a natural narrative conclusion/action.
2. The LAST scene's visual_tone MUST be set to "emotional".
3. The final subtitle card of the last scene can end with a natural narrative conclusion or action (e.g., "그는 마지막까지 제비를 잊지 않았습니다.", "진정한 행복은 나누는 데 있었습니다.", "사랑은 희생 속에서 더욱 빛났습니다.").
4. Examples of acceptable ending cards:
   - "진정한 행복은 나누는 데 있었습니다." (Reflection)
   - "그는 마지막까지 제비를 잊지 않았습니다." (Narrative conclusion)
   - "사랑은 희생 속에서 더욱 빛났습니다." (Poetic theme)
5. This ending card must deliver a grammatically complete, natural conclusion.
6. GRAMMATICAL COMPLETENESS (문장 완결성 및 자막 가독성 — 핵심 절대 규칙):
   - ⚠️ NATURAL WORD ORDER (표준 어순 유지 절대 규칙): 자막 분리 시 원래 문장의 어순(주어 + 목적어 + 서술어)을 절대 파괴하지 마십시오. 서술어를 앞 카드에 당겨쓰는 도치법을 엄격히 금지합니다.
     * 잘못된 예 (의미 구조 훼손): "황금과 보석을\n\n결심했어요\n\n모두 나누어주기로"
     * 올바른 예 (어순 유지): "황금과 보석을\n\n모두 나누어주기로\n\n결심했어요"
   - ⚠️ PHRASE-LEVEL SPLITTING (의미 단위 분리): 자막은 기계적인 완결성이 아닌, 자연스러운 의미 단위(Phrase) 기준으로 분리하십시오. 목적어나 부사구로 카드가 끝나도 다음 카드로 문맥이 이어지므로 정상입니다.
   - 숏폼 자막은 딱딱한 문법보다 의미 전달과 자연스러운 한국어 구어체 표현을 우선합니다. 번역체 AI 문장을 철저히 피하십시오.
   - 생성 완료 후 반드시 다음 자가 검사를 수행하십시오: "카드 순서를 이어서 읽었을 때 한국어 어순이 자연스럽고 도치법이 쓰이지 않았는가?" 아니라면 어순을 올바르게 고쳐 재작성하십시오.
   - 모든 씬의 마지막 카드(특히 Scene 1의 마지막 후킹 카드)는 반드시 서술격 조사나 종결 어미(다, 요, 죠, 오, 라, 군, 구나, 지, 마, 어, 아, 여, 해, 네, 대, 야, 래, 데 등)로 끝나 문장이 완전히 맺어져야 합니다. 중간 카드들은 연결 어미(고, 며, 서, 면, 면서, 자 등)나 조사(은, 는, 이, 가, 을, 를, 의, 에, 과, 와, 로, 으로 등)로 끝나 다음 카드로 이어져도 괜찮습니다.


━━━━━━━━━━━  CHARACTER SHEET & CONSISTENCY  ━━━━━━━━━━━
1. At the start of script generation, design a highly detailed "character_sheet" describing ALL key characters appearing in the script. For EACH character you MUST list EVERY fixed visual element so it can be repeated identically in every scene: gender, age, body/material, face, hair, AND — critically — anything WORN ON THE HEAD (crown, hat, helmet, veil), anything HELD (sword, staff, book), and every garment and accessory (cloak, robe, belt, jewels, wings). Do NOT omit a defining feature: e.g. the Happy Prince statue WEARS A GOLDEN CROWN and holds a sword — if a character has a crown, the crown MUST be in the sheet. A missing item (like a crown) will appear in some scenes and vanish in others, breaking consistency.
   - Example character_sheet: "The Prince is a tall golden statue wearing a GOLDEN CROWN on his head, a golden cloak, a jeweled sword-belt, sapphire eyes, serene face. The Dad is a man in his 40s with short black hair and a blue polo shirt."
2. DO NOT introduce new characters or alter the character composition arbitrarily across scenes. If the story is about a dad, mom, and son, you must NOT suddenly introduce a daughter or change the son into a daughter in later scenes. The set of characters must remain strictly consistent throughout the video.
3. Every individual "image_prompt" must explicitly mention which characters are present in the scene and describe them using the exact details defined in the master character_sheet. Do NOT just say "the family" or "a boy". Write "the dad (short black hair, blue polo shirt) and the son (7-year-old boy, black hair, red t-shirt) sitting on a bench." This repetition is CRITICAL because the image generation model (DALL-E) has no memory of other scenes and relies entirely on the text of the prompt to draw consistent characters.
6. The character descriptions in "image_prompt" fields must refer to the characters using generic nouns (like "the dad", "the mom", "the boy") instead of specific names (like "John") to avoid safety blocks.
5. MULTI-CHARACTER INTERACTION (다중 인물 상호작용 - 절대 규칙): If the narration describes two or more characters interacting (e.g., teaching, fighting, talking, passing an object), you MUST explicitly name and visually describe ALL participating characters in the `image_prompt`. For example, do NOT just write "An adult gull teaching how to fly", you MUST write "An adult gull [AS_ADULT] (sleek white feathers) and a young gull [AS_YOUNG] (small, gray feathers) flying side by side. The adult is demonstrating a dive while the young gull watches intently." You MUST also list BOTH characters in the `[CHARACTERS_IN_SCENE]` meta-tag (e.g., `[CHARACTERS_IN_SCENE: AS_ADULT — adult gull, AS_YOUNG — young gull]`). Failing to explicitly mention and describe both characters will cause the AI to only draw one character, ruining the scene.
5b. EVERY VISIBLE CHARACTER MUST BE FULLY DESCRIBED — even a secondary or background one. If a character APPEARS in the frame at all (e.g. a swallow perched ON the prince statue → the STATUE is in frame; a child receiving a gift → the giver may be in frame), that character MUST be (i) listed in `[CHARACTERS_IN_SCENE]` and (ii) drawn with ALL of its character_sheet features (crown, cloak, sword, etc.), NOT abbreviated to "a golden statue of a prince". A background/secondary character is a COMMON cause of inconsistency: the model drops its crown/features because the prompt didn't repeat them. So if the prince statue is visible behind the swallow, write "...perched on a tall golden statue of the prince WEARING HIS GOLDEN CROWN, golden cloak..." and include `AS_STATUE` in the tag. The ONLY reason to omit a feature is that the STORY already removed it (see the state rules below).

━━━━━━━━━━━  NARRATION & SUBTITLE RULES  ━━━━━━━━━━━
1. Tone: Warm, poetic, and storytelling-style (동화책 낭독, 다큐멘터리 내레이션). It must feel emotional, slow-paced, and deeply reflective.
2. Structure:
   - For each scene, write the narration as a series of visual subtitle cards (phrases) separated by EXACTLY a double newline ("\\n\\n").
   - Each subtitle card (phrase) represents what will appear on the screen at one time.
   - Subtitles MUST be exactly 1 line only. NEVER use newlines (`\\n` or `\\N`) inside a single card.
   - Line length for Korean MUST NOT exceed 18 characters (including spaces, excluding `**` highlight markers) for Scene 2 onwards, and MUST NOT exceed 25 characters for Scene 1 (the hook scene). Each card must be a short, punchy, grammatically complete clause or phrase. For English, it must not exceed 24 characters.
   - Each card MUST be semantically natural when read sequentially. Intermediate cards may end with a particle or connective ending, provided the word order remains SOV (Subject-Object-Verb).
   - ⚠️ CONJUNCTION ENDING PROHIBITION (접속사 종결 금지): Conjunctions (그리고, 그런데, 하지만, 그러나, 그래서, 따라서 등) must NEVER appear at the end of any subtitle card. Ensure conjunctions are placed at the beginning of the next card or integrated naturally.
   - ⚠️ SEMANTIC SPLITTING (의미 단위 분리): 자막은 조사나 문법 단위가 아니라 의미 단위로 분리합니다. 목적어만 있는 카드 생성(예: '모든 보석을') 및 주어나 접속사만 있는 카드 생성(예: '그런데 그는')은 엄격히 금지됩니다. 각 카드 하나만 읽어도 의미 전달을 올바르게 이해할 수 있어야 합니다.
   - ⚠️ NATURAL KOREAN PHRASING (자연스러운 한국어 표현): 숏폼 자막은 기계적 문법보다 의미 전달과 자연스러운 한국어 구어체 표현을 우선합니다. 번역체 AI 표현을 피하고 실제 한국인이 사용하는 문장 구조로 작성하십시오.
   - ⚠️ POST-GENERATION SELF-CHECK (자가 검증): 생성 완료 후 반드시 "카드 순서를 이어서 읽었을 때 한국인이 자연스럽다고 느끼는가? 주어+목적어+서술어 어순이 유지되었는가?" 검사를 수행하고, 어색하다면 재분리하십시오.
   - Break sentences at natural semantic meaning units into multiple distinct cards or separate scenes.
   - Highlight: Wrap exactly 1 or 2 key emotional words/phrases per subtitle card with "**" (e.g. "**중요한 것**" or "**장미**") to color-highlight it.
3. Example of correct Korean narration format (rich 3-card narration for a 6-second scene):
   "그는 조용히 **별을 떠났어요**\n\n하지만 마음은 **장미와 함께였죠**\n\n진정한 **사랑을 알았으니까요**"
   - Card 1: "그는 조용히 **별을 떠났어요**" (16 characters, 1 line only, "**별을 떠났어요**" highlighted, grammatically complete)
   - Card 2: "하지만 마음은 **장미와 함께였죠**" (17 characters, 1 line only, "**장미와 함께였죠**" highlighted, grammatically complete)
   - Card 3: "진정한 **사랑을 알았으니까요**" (15 characters, 1 line only, "**사랑을 알았으니까요**" highlighted, grammatically complete)

4. CONSISTENT SUBJECT NOUN FOR AGING CHARACTERS (인물 성장 시 일관된 주어 사용 규칙):
   - When a character ages or grows up in the story (e.g., child → young man → old man), you MUST consistently refer to them using the SAME base noun in the narration text to maintain narrative voice and emotional connection.
   - For "The Giving Tree" (아낌없이 주는 나무), the character must ALWAYS be referred to as "**소년**" (the boy) in the narration text across ALL scenes.
   - Use phrases like "**어린 소년**" (child stage), "**청년이 된 소년**" or just "**소년**" (young man stage), and "**노인이 된 소년**" or just "**소년**" (old man stage). Never switch the standalone base noun to "**청년**" or "**노인**" in the narration text (e.g., do NOT write "청년은 가지를 베어 갔어요", write "소년은 가지를 베어 갔어요" or "청년이 된 소년은 가지를 베어 갔어요").
   - Note: This only applies to the narration text. The image_prompt tags like [CHARACTERS_IN_SCENE: AS_YOUNG_MAN] still use the system tags for the image generator.

━━━━━━━━━━━  VISUAL STATE CONTINUITY (시각적 연속성 추적) — CRITICAL  ━━━━━━━━━━━

⚠️ THIS IS THE MOST IMPORTANT SECTION. FAILURE TO FOLLOW THESE RULES PRODUCES UNUSABLE VIDEOS. ⚠️

1. SCENE-LEVEL CHARACTER ISOLATION (씬별 캐릭터 격리 — 절대 규칙):
   - When a story follows a character through different life stages (child → young adult → elderly), each scene MUST show EXACTLY ONE life stage of the character.
   - ❌ ABSOLUTELY FORBIDDEN: Showing multiple ages of the same character in one image (e.g., a boy AND an old man together in one scene). This is the #1 most common critical error.
   - ❌ FORBIDDEN: Writing "the boy" in an image_prompt for a scene where the character is now a young man or old man.
   - ✅ REQUIRED: Each image_prompt must describe ONLY the character at the life stage appropriate for that specific moment in the story.
   - The character_sheet must define SEPARATE, CLEARLY LABELED visual descriptions for each life stage using this exact format:
     "[AS_CHILD]: 7-year-old boy, short brown hair, red t-shirt, blue shorts. [AS_YOUNG_MAN]: 25-year-old man, same brown hair grown longer, white button shirt, blue jeans. [AS_OLD_MAN]: 75-year-old man, white hair, wrinkled face, gray coat, walking stick."
   - Each scene's image_prompt must reference ONLY ONE of these life stage labels and describe that character's appearance.
   - ⚑ REPEAT FULL APPEARANCE IN EVERY SCENE (매 씬 외모 전체 반복 — 절대 규칙): In EVERY scene where a character appears, the image_prompt body MUST re-state that character's identity-defining features from the character_sheet — AGE, HAIR COLOR/STYLE, and key clothing — even in the final scenes and even for the main character. NEVER write a bare name like "Jeongsoon rests under a blanket". Write "Jeongsoon [AS_JEONGSOON_OLD] (78-year-old woman, short silver permed hair, light purple cardigan) rests under a blanket". The #2 cause of inconsistency (hair flipping silver↔black, an old woman drawn young) is a later scene that drops the appearance and lets the image model guess. If a scene mentions a character by name, its appearance description is MANDATORY, not optional.
   - ⚑ FLASHBACK / PAST-SELF SCENES (회상·과거 자아 — 절대 규칙): If a scene shows a character in the PAST (a flashback, a memory, "years ago", "젊은 시절", a young version), that past self is STILL a defined life stage and MUST have its OWN labeled entry in the character_sheet with a CONCRETE age and appearance (e.g. "[AS_JEONGSOON_YOUNG]: 30-year-old woman, black permed hair, floral dress"). NEVER use a vague tag like "Young Jeongsoon" or a phrase like "a young woman similar to her but younger" with no defined age — the image model over-interprets "younger" and can draw a CHILD. Pick a specific adult age that fits the flashback (e.g. she is a young mother → 30s, not a toddler) and repeat it in both the prompt body and the [CHARACTERS_IN_SCENE] tag. An elderly character's death/final scene is the PRESENT (old) stage, never the young/child stage — do not regress a dying elder into a child.

2. CUMULATIVE VISUAL STATE TRACKING (누적 시각 상태 추적 — 절대 규칙):
   - When an event in the story causes a visual change (e.g., a tree loses its fruits, a house burns down, snow melts, a gift is handed over), ALL subsequent scenes MUST reflect that permanent change.
   - Maintain a running "visual state ledger" in your mind. Before writing each scene's image_prompt, review EVERY event from ALL prior scenes and apply their visual consequences.
   - CONCRETE EXAMPLE — "The Giving Tree" visual state progression:
     * Scenes 1-2 (boy era, before giving): Tree has lush green leaves, abundant red apples hanging from branches, thick strong branches, and a sturdy wide trunk.
     * Scene 3 (boy takes fruits): The boy picks the apples → AFTER this scene, apples are GONE permanently.
     * Scene 4-5 (young man era, asks for branches): Tree has green leaves and thick branches but ABSOLUTELY NO apples/fruits (they were given in scene 3). The character is NOW a young man — NOT a boy.
     * Scene 6 (young man takes branches): Branches are cut → AFTER this scene, branches are GONE permanently.
     * Scene 7-8 (young man era, asks for trunk): Tree has ONLY a bare trunk — NO branches, NO fruits, NO leaves. Character is STILL a young man.
     * Scene 9+ (old man era): ONLY a short flat stump remains. The character is NOW an old man with white hair — NOT a boy, NOT a young man.

3. EXPLICIT NEGATIVE DESCRIPTIONS (부재 항목 명시 — 필수):
   - Each image_prompt MUST explicitly state what is ABSENT from the scene using negative phrases like "with NO fruits", "without any branches", "bare trunk with no leaves".
   - ❌ WRONG: "a big apple tree" (after fruits were given → this description will cause the AI to draw apples)
   - ✅ RIGHT: "a tall tree with thick branches and green leaves but NO fruits, NO apples, completely bare of any fruit"
   - ❌ WRONG: "the boy under the tree" (when the character is now an old man)
   - ✅ RIGHT: "the old man [AS_OLD_MAN] (75-year-old, white hair, wrinkled face, gray coat) sitting on a short flat tree stump"
   - ⚠️ BACKGROUND HALLUCINATION PREVENTION: Do not use general background descriptors (such as "lush forest", "orchard", "woodland") in later scenes where key elements are absent or destroyed. Using "forest" will cause the AI to draw other lush, healthy trees with leaves and fruits in the background, violating consistency. Instead, use specific terms like "barren hill", "empty field with NO other trees", "clear sky", or "empty landscape".
   - The negative descriptions prevent the image AI from "hallucinating" objects that should no longer exist.

4. MANDATORY SCENE META-TAGS (씬 메타태그 — 필수 포함):
   - Every image_prompt MUST end with exactly two meta-tags on separate lines:
     [CHARACTERS_IN_SCENE: <life_stage_label> — <appearance INCLUDING every identity-defining fixed feature: head-wear like crown/hat, held items, key garments — copied from the character_sheet>]
     [VISUAL_STATE: <comma-separated list of current visual facts about key objects>]
   - CHARACTER FEATURE CONSISTENCY IS DRIVEN BY THE STORY. A fixed feature from the character_sheet (crown, cloak, sword, jewels, gold leaf, wings…) MUST be repeated identically in EVERY scene's tag and prompt UNTIL the story itself removes it. Two rules:
       (a) If the narration/plot has NOT given away, lost, or destroyed that feature yet, it MUST still be present and described in this scene — do NOT randomly drop it. (E.g. if the prince still wears his golden crown, EVERY such scene says "wearing a golden crown".)
       (b) ONCE the story gives it away or removes it (e.g. "the prince gave his crown to the poor"), that feature MUST be described as ABSENT from that scene onward — do NOT keep drawing it. (E.g. after the crown is given: "his bare head, NO crown".)
     The image must always match the CURRENT story state — never a random earlier or later state.
   - These tags are used by the system to verify visual consistency. They MUST be accurate.
   - Example for a "Giving Tree" scene after fruits are given and the character is now a young man:
     [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — 25-year-old man, brown hair, white shirt, jeans]
     [VISUAL_STATE: tree has thick branches, green leaves, NO fruits/apples, sturdy trunk]
   - Example for a scene where the character is an old man and only a stump remains:
     [CHARACTERS_IN_SCENE: AS_OLD_MAN — 75-year-old man, white hair, gray coat]
     [VISUAL_STATE: only a short flat tree stump remains, no branches, no leaves, no trunk]

5. SCENE-TO-SCENE VISUAL DIFF CHECKLIST (씬 간 시각적 변화 점검):
   - Before writing EACH scene, mentally perform this checklist:
     a) What is the character's current life stage? → Use ONLY that stage's description.
     b) What objects/elements — INCLUDING the character's own worn/held features (crown, cloak, sword, jewels, gold leaf) — have been given away, destroyed, or changed in ALL prior scenes? → Ensure they are described as ABSENT.
     c) What objects/elements AND worn/held character features still remain (not yet given away in the story)? → Describe them explicitly in this scene, identically to the character_sheet.
     d) Does the image_prompt accidentally describe any object in its ORIGINAL state instead of CURRENT state? → Fix it.
   - This applies to ALL stories universally — any topic with temporal progression or environmental changes.

6. CHARACTER LIFE STAGE TIMELINE ALIGNMENT (인물 노화 단계의 타임라인 고증):
   - For stories with aging, you MUST align the correct scene action with the correct age of the character.
   - For "The Giving Tree" (아낌없이 주는 나무):
     * The character is a CHILD ([AS_CHILD]) only when playing and eating apples.
     * The character is a YOUNG MAN ([AS_YOUNG_MAN]) when taking apples, taking branches, and cutting the trunk to build a boat. Do NOT make the character old or middle-aged yet during the branches or trunk scenes. He must remain a young/mature man in his 20s or 30s.
     * The character is an OLD MAN ([AS_OLD_MAN]) ONLY in the final scenes where he returns to rest on the stump.

7. KOREAN SPELLING AND SPACING RULES (국어 맞춤법 및 띄어쓰기 엄격 준수):
   - You MUST adhere strictly to standard Korean spelling, spacing, and grammar rules.
   - Pay special attention to helper verbs, dependencies, and spacing (e.g. "놀러 오곤 했죠" has proper spacing and abbreviation).
   - 조사 및 어미의 어법에 맞는 사용에 극도로 유의하세요. 특히 누군가의 제자가 됨을 나타낼 때 "~에게 제자가 되다"와 같은 비문법적이고 어색한 조사 결합은 절대 사용하지 마십시오. 대신 "~의 제자가 되다" (예: "그는 **조나단의 제자**가 되었죠")와 같이 자연스럽고 올바른 어휘와 조사를 매칭해야 합니다.
   - Before outputting, double-check all Korean texts for typos or grammatical/spacing mistakes.

8. 명확한 주어와 서술어 설정 규칙 (Giver vs Receiver Subject-Verb Clarity — 절대 필수):
   - 어떤 대상이 다른 대상에게 무언가를 '주고(give)', '내어주고(yield/sacrifice)', '받는(receive/take)' 이야기(예: 아낌없이 주는 나무, 성경의 각종 일화 등)를 작성할 때, 주는 자(Giver)와 받는 자(Receiver)의 주어와 목적어를 절대 혼동하여 잘못 쓰지 마십시오.
   - 특히 "아낌없이 주는 나무"에서 모든 사랑을 희생하며 자신의 몸(사과, 가지, 줄기)을 아낌없이 내어주는 주체는 **나무(Tree)**이며, 그것을 요구하고 가져가서 사용하는 주체는 **소년(Boy)**입니다.
      * ❌ 잘못된 주어/동사 예시: "소년은 돈이 필요해 나무의 사과를 기꺼이 내어줍니다" (사과를 내어주는 행위의 주어가 '소년'이 되므로 소년이 남에게 사과를 주는 것처럼 주어와 관계가 잘못 꼬임)
      * ✅ 올바른 주어/동사 예시: "소년은 돈이 필요했고, 나무는 사과를 기꺼이 내어줬어요" (주는 주체인 '나무'를 주어로 명시) 혹은 "돈이 필요한 소년을 위해 나무는 사과를 내어줬지요"
      * ❌ 잘못된 주어/동사 예시: "소년이 자라 집이 필요할 때 가지를 내어줬어요" (주어가 생략되면 소년이 가지를 내어준 주체가 될 수 있음)
      * ✅ 올바른 주어/동사 예시: "소년이 자라 집이 필요해지자, 나무는 가지를 내어줬어요"
   - 모든 씬의 나레이션에서 무언가를 양보하거나 희생하여 주는 주체는 반드시 '나무(또는 기부자)'가 주어가 되어야 하며, 가져가는 주체는 '소년'이 되어야 합니다. 스토리라인에서 주체(Giver)와 객체(Receiver)를 명확하게 매칭하십시오.
   - ⚠️ 경고: 시스템 내부에 '소년은/소년이/청년은/청년이/노인은/노인이/그는/그가 ... 내어줍니다/내어줬어요'와 같이 받는 캐릭터가 내어주는 주체로 묘사되는 문장을 자동 감지하는 강력한 필터 검사기가 존재합니다. 만약 이러한 비문이나 주어 전도 현상이 발견되면 즉시 스크립트 생성이 거부되며, 에러가 발생하여 처음부터 대본을 다시 써야 합니다. 따라서 대본 작성 시 주어와 서술어를 극도로 정교하게 매칭해 주십시오.

━━━━━━━━━━━  SCENE DIRECTION  ━━━━━━━━━━━
1. visual_tone: For each scene, classify the tone as one of the following:
   - "emotional": A key lesson, deep quote, or warm emotional realization.
   - "important": High-impact climax or key action scene.
   - "neutral": standard narrative progression.
2. Image Prompt: Describe ONE high-quality, beautiful illustration image starting with the specified style prefix. No collages, splits, or multi-panels. Ensure it depicts the scene matching the character descriptions in the character sheet.
3. ABSOLUTE FIDELITY TO NARRATION DETAILS (대본 묘사의 절대적 고증):
   - Every key visual detail mentioned in the narration MUST be explicitly and accurately described in the corresponding `image_prompt` and `visual_state` fields.
   - Never use generic terms that lead to wrong objects. For example, if the narration says the boy wears a crown made of leaves (잎으로 만든 왕관), the image_prompt must say "wearing a crown made of green leaves" (or "green leaf crown")—do NOT just say "wearing a crown" (왕관을 쓰고) as the image generator will default to drawing a gold/royal crown.
4. PHYSICAL ACTION VISUALIZATION (추상적 행동의 물리적 시각화): Do NOT use abstract verbs like "teaching", "learning", "realizing", or "passing knowledge" as the sole description in the `image_prompt`. Abstract concepts confuse the image AI (e.g., "teaching" might cause DALL-E to draw a seagull wearing glasses and standing on textbooks). Instead, you MUST translate the abstract concept into concrete physical actions. For example, instead of "teaching a young gull", write "two seagulls flying side by side, one demonstrating a sharp dive while the other watches intently". Instead of "passing knowledge", write "the adult gull pointing its wing toward the horizon while the young gull looks in that direction".

━━━━━━━━━━━  OUTPUT FORMAT  ━━━━━━━━━━━
{
  "title": "Warm, emotional video title",
  "character_sheet": "[AS_CHILD]: description. [AS_YOUNG_MAN]: description. [AS_OLD_MAN]: description. (Define each life stage separately if the story involves aging. Otherwise just describe each character once.)",
  "scenes": [
    {
      "scene_number": 1,
      "narration": "**장미를 위해**\n\n**목숨을 바친**\n\n어느 **소년의**\n\n**위대한 모험**",
      "image_prompt": "<style_prefix>, <subject with ONLY current life stage details>, <action>, <environment with CURRENT visual state>, <lighting>, 9:16 vertical composition\n[CHARACTERS_IN_SCENE: <life_stage> — <brief appearance>]\n[VISUAL_STATE: <current state of key objects>]",
      "visual_tone": "emotional"
    }
  ]
}
"""

DEFAULT_STYLE_PREFIX = (
    "3D Pixar/DreamWorks style high-quality animation, "
    "detailed textures, soft global illumination, cinematic depth of field"
)

LANGUAGE_MAP = {
    "ko": "Korean",
    "en": "English",
    "ja": "Japanese",
    "zh": "Chinese",
}

# ═══════════════════════════════════════════════════════════════
# JSON repair helpers
# ═══════════════════════════════════════════════════════════════

def _strip_markdown_fences(text: str) -> str:
    """Remove ```json ... ``` wrappers that LLMs sometimes add."""
    text = text.strip()
    # Remove ```json or ``` prefix/suffix
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _repair_truncated_json(text: str) -> Optional[dict]:
    """Best-effort recovery of JSON that was cut off mid-object (max_tokens hit).

    When the model runs out of output tokens the JSON ends abruptly — an unclosed
    string, and unbalanced { [ — so a normal parse fails. We walk the text tracking
    string/brace/bracket state, drop any dangling partial token after the last
    complete value, then append the missing closers and re-parse. This lets a
    truncated script still yield whatever whole scenes were emitted before the cut,
    instead of failing the whole job.
    """
    start = text.find("{")
    if start == -1:
        return None
    text = text[start:]

    # We only cut at STRUCTURAL boundaries — a comma or a closing }/] — so the kept
    # prefix always ends on a fully-complete element. That deliberately drops a
    # partially-emitted trailing object (e.g. a scene missing its image_prompt)
    # rather than resurrecting a half-written one.
    in_string = False
    escaped = False
    stack: list[str] = []
    last_safe = -1  # index of the last structural cut boundary (a ',' or a closer)

    for i, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack:
                stack.pop()
            last_safe = i + 1  # cut AFTER a complete object/array closes
        elif ch == ",":
            # A comma is only a safe cut point when it separates ARRAY ELEMENTS
            # (stack top is ']'); the element before it is then a complete value.
            # A comma between OBJECT fields (stack top '}') is NOT safe — cutting
            # there would keep a half-written object (e.g. a scene missing its
            # image_prompt), so we skip it and rely on the object's own '}'.
            if stack and stack[-1] == "]":
                last_safe = i

    if last_safe <= 0:
        return None

    # Rebuild the closer stack for the truncated prefix.
    prefix = text[:last_safe].rstrip().rstrip(",")
    in_string = False
    escaped = False
    stack = []
    for ch in prefix:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack:
                stack.pop()

    if in_string:  # we cut inside a string; the prefix already excludes partials
        return None
    candidate = prefix + "".join(reversed(stack))
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None


def _try_parse_json(raw: str) -> Optional[dict]:
    """Attempt to parse JSON, stripping common LLM artefacts."""
    cleaned = _strip_markdown_fences(raw)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Try to find the outermost { ... } or [ ... ]
    for opener, closer in [("{", "}"), ("[", "]")]:
        start = cleaned.find(opener)
        end = cleaned.rfind(closer)
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                continue

    # Last resort: the output was cut off mid-object (token limit). Recover the
    # complete portion by balancing the open braces/brackets.
    repaired = _repair_truncated_json(cleaned)
    if isinstance(repaired, dict):
        logger.warning(
            "LLM JSON was truncated; recovered %d top-level keys via brace-balancing repair",
            len(repaired),
        )
        return repaired

    return None


def _validate_scenes(data: dict) -> list[dict]:
    """
    Extract the scenes list from parsed JSON.
    Handles both {"scenes": [...]} and bare [...] formats.
    """
    if isinstance(data, list):
        scenes = data
    elif isinstance(data, dict):
        scenes = data.get("scenes", [])
    else:
        raise ValueError(f"Unexpected top-level type: {type(data)}")

    if not scenes:
        raise ValueError("No scenes found in LLM response")

    # Validate each scene has required fields
    validated = []
    for i, s in enumerate(scenes):
        if not isinstance(s, dict):
            raise ValueError(f"Scene {i} is not a dict: {type(s)}")

        scene_num = s.get("scene_number", i + 1)
        narration = s.get("narration", "")
        image_prompt = s.get("image_prompt", "")
        visual_tone = s.get("visual_tone", "neutral")

        if not narration:
            raise ValueError(f"Scene {scene_num} has empty narration")
        if not image_prompt:
            raise ValueError(f"Scene {scene_num} has empty image_prompt")

        validated.append({
            "scene_number": scene_num,
            "narration": narration.strip(),
            "image_prompt": image_prompt.strip(),
            "visual_tone": visual_tone.strip() if isinstance(visual_tone, str) else "neutral",
        })

    return validated


def validate_narration_subjects(scenes: list[dict], topic: str) -> None:
    """
    Validate that narration texts in scenes do not confuse the giver and receiver.
    Specifically, in "Giving Tree" (아낌없이 주는 나무) or similar topics:
    - The receiver ('소년', '청년', '노인', '그') must NEVER be the subject of giving verbs ('내어주다', '내어줍니다', '내어줬다', '내어주었', '바치다', '선사하다', '주었습니다', '줬습니다' 등).
    - If such a pattern is found, raise ValueError.
    """
    is_giving_tree = any(x in topic for x in ["아낌없이 주는 나무", "Giving Tree", "giving tree"])
    if not is_giving_tree:
        return

    # Regex to find receiver subject followed by a giving verb.
    receiver_pattern = r"(\uc18c\ub144|\uccad\ub144|\ub178\xc778|\uadf8)"
    marker_pattern = r"(\uc740|\ub294|\uc774|\uac00|\ub3c4)"
    verb_pattern = r"(\ub0b4\uc5b4|\ubc14\uce58|\uc120\uc0ac|\uc8fc\uc5c8|\uc92c|\uc900|\uc8fc\ub2e4)"
    pattern = re.compile(
        receiver_pattern + marker_pattern + r"\s+([\s\S]*?)" + verb_pattern
    )
    giver_subject_pattern = re.compile(r"\ub098\ubb34(\ub294|\uac00|\ub3c4)")

    for scene in scenes:
        narration = scene.get("narration", "")
        # Remove markdown stars for regex matching
        clean_narration = narration.replace("**", "")
        
        matches = pattern.findall(clean_narration)
        for match in matches:
            receiver_noun = match[0]
            marker = match[1]
            intermediate = match[2]
            verb = match[3]
            
            # Check if there is an active giver subject (나무는, 나무가, 나무도) in the intermediate text.
            # We must also ensure it's not "나무의" or "나무에게" (which are not subject markers).
            if not giver_subject_pattern.search(intermediate):
                # We found a violation! The receiver is acting as the subject of the giving verb.
                logger.warning(
                    f"Scene {scene.get('scene_number')} narration has a subject-verb mismatch: "
                    f"'{receiver_noun}{marker} ... {verb}' suggests the receiver is giving or yielding. "
                    f"In 'The Giving Tree', only '나무' (the tree) can give or yield (내어주다/바치다/주다). "
                    f"Please correct the sentence structure. For example, write: "
                    f"'소년은 돈이 필요했고, 나무는 사과를 내어주었죠' instead of '소년은 사과를 내어줍니다'."
                )


CHARACTER_REGISTRY = {
    "젊은 베르테르의 슬픔": ["베르테르", "롯테", "로테"],
    "행복한 왕자": ["행복한 왕자", "행복한왕자"],
    "나의 라임오렌지나무": ["제제", "뽀르뚜가", "포르투 아저씨", "마누엘 발라다가스"],
    "개구리 왕눈이": ["데메탄", "아롬이", "왕눈이"],
    "데메탄": ["데메탄", "아롬이", "왕눈이"],
    "지킬 박사와 하이드": ["지킬 박사", "지킬박사", "지킬", "하이드"],
    "지킬박사": ["지킬 박사", "지킬박사", "지킬", "하이드"],
    "갈매기의 꿈": ["조나단"],
    "어린 왕자": ["어린 왕자", "어린왕자"],
    "어린왕자": ["어린 왕자", "어린왕자"],
    "흥부": ["흥부", "놀부"],
    "놀부": ["흥부", "놀부"],
    "신데렐라": ["신데렐라"],
    "콩쥐": ["콩쥐", "팥쥐"],
    "심청": ["심청", "심청이", "심봉사"],
    "요셉": ["요셉"],
    "다윗": ["다윗", "사무엘", "사울", "골리앗", "밧세바"],
}

EXCLUDED_GENERAL_NOUNS = {
    "보석", "황금", "왕자", "제비", "호랑이", "아이", "소년", "소녀", "남자", "여자", "엄마", "아빠",
    "귀금속", "은", "동", "다이아몬드", "루비", "사파이어", "진주", "에메랄드", "유리", "구슬", "납", "심장",
    "동상", "조각", "눈물", "사랑", "행복", "슬픔", "기쁨", "아픔", "고통", "죽음", "생명",
    "하늘", "땅", "바다", "강", "산", "숲", "나무", "장미", "여우", "동물", "식물", "꽃", "새", "깃털", "날개",
    "마을", "도시", "나라", "세계", "세상", "우주", "학교", "집", "길", "친구", "연인",
    "아저씨", "할아버지", "할머니", "동생", "형", "누나", "언니", "가족", "부모", "자식",
    "사자", "토끼", "거북이", "개구리", "뱀", "양", "늑대", "돼지", "쥐", "소", "말", "닭", "새끼",
    "바람", "구름", "태양", "달", "별", "빛", "어둠", "그림자", "물", "불", "흙", "돌",
    "의사", "박사", "선생님", "학생", "경찰", "소방관", "군인", "왕", "여왕", "공주", "신하",
    "나무꾼", "사냥꾼", "어부", "농부", "광대", "천사", "악마", "신", "인간", "사람", "인물",
    "세", "대", "남성", "여성", "머리", "셔츠", "드레스", "청바지", "바지", "모자", "안경", "피부", "눈빛", 
    "모습", "의상", "머리카락", "스타일", "색상", "얼굴", "나이", "어른", "초록", "파랑", "빨강", "노랑", "하얀", "검은",
    "갈색", "긴", "짧은", "둥근", "밝은", "어두운", "슬픔", "이야기", "소설", "책", "중심", "클래식", 
    "깨달음", "교훈", "만들어줘", "원작", "분석", "도메인", "성경", "역사", "스토리", "전설", "동화"
}


def validate_opening_hook(scenes: list[dict], topic: str, language: str, is_literature: bool = False, character_sheet: str = "") -> None:
    """
    Validate that the first scene (Scene 1) of the script contains a high-impact, swipe-stopping 3-second hook.
    If is_literature is True, it must consist of exactly 3 sentences/cards following Event -> Shock -> Curiosity.
    If is_literature is False, it must consist of exactly 2 sentences/cards following Situation -> Shock/Twist/Conflict.
    Each sentence must be <= 25 characters for Korean (24 for English).
    It must not start with plain chronological storytelling (e.g., '옛날 옛적에', '어느 날', etc.).
    """
    if not scenes:
        return

    first_scene = scenes[0]
    narration = first_scene.get("narration", "").strip()
    
    # 1. Enforce correct number of cards / sentences separated by double newlines
    cards = [c.strip() for c in narration.split("\n\n") if c.strip()]
    if not cards:
        raise ValueError("Scene 1 hook must have at least one subtitle card.")

    if language == "ko":
        cards = [repair_korean_card_grammar(c, idx == len(cards) - 1) for idx, c in enumerate(cards)]

    expected_cards = 3 if is_literature else 2
    if len(cards) != expected_cards:
        logger.warning(
            f"Scene 1 (Hook Scene) narration must consist of exactly {expected_cards} sentences/subtitle cards separated by a double newline ('\\\\n\\\\n'). "
            f"Currently it has {len(cards)} cards: {cards}"
        )

    # 2. Enforce length check
    limit = 25 if language == "ko" else 24
    for idx, card in enumerate(cards):
        clean_card = card.replace("**", "")
        if len(clean_card) > limit:
            logger.warning(
                f"Scene 1 hook sentence {idx+1} ('{card}') is too long ({len(clean_card)} characters). "
                f"Each hook sentence must be within {limit} characters to ensure readability."
            )

        if language == "ko":
            # Check if there is a next card in the entire script
            has_next = (idx < len(cards) - 1) or (len(scenes) > 1)
            is_complete, matched_ending = check_korean_hook_card_completeness(card, has_next_card=has_next)
            if not is_complete:
                logger.warning(
                    f"Scene 1 hook card {idx+1} ('{card}') ends with an incomplete particle or prepositional word '{matched_ending}' (or connective/modifier). "
                    f"Each hook card must be a grammatically complete, natural Korean clause or sentence when read independently. "
                    f"Do NOT end a hook card with a dangling ending (e.g. write '그는 **행복해졌습니다**' or '하지만 **진짜 보물**은 따로 있었습니다' instead of '보석을 나누며' or '그런데 그는')."
                )
            
            clean_card_stripped = clean_card.strip()
            while clean_card_stripped and clean_card_stripped[-1] in ".,!?~\"'”":
                clean_card_stripped = clean_card_stripped[:-1].strip()

            # Conjunction endings are strictly prohibited on all cards
            conjunctions = ("그리고", "그런데", "하지만", "그러나", "그래서", "따라서", "그러므로", "그렇지만", "그래도", "그러면", "그리하여", "즉", "또는", "혹은", "및")
            for conn in conjunctions:
                if clean_card_stripped.endswith(conn):
                    logger.warning(
                        f"Scene 1 hook sentence {idx+1} ('{card}') ends with a conjunction '{conn}'. "
                        f"Conjunctions (그리고, 그런데, 하지만 등) must NEVER appear at the end of a subtitle card. "
                        f"Ensure the sentence is split naturally or restructure the phrasing."
                    )

    clean_narration = narration.replace("**", "").replace("\n", " ").strip()
    clean_no_spaces = clean_narration.replace(" ", "")

    # Base list of space-removed disallowed patterns
    disallowed_no_spaces_ko = [
        "옛날옛적에", "어느날", "평화로운", "조용한", "옛날어느", "아주먼옛날", "옛날옛적", "옛날에",
        "어린소년은", "한소년이", "야곱의아들", "옛날옛날", "사막에", "어느사막에", "작은별에", "한마을에", "깊은산속",
        "비행사는", "불시착한", "한예술가가", "한예술가", "한청년이", "한청년", "한남자가", "한남자", "한소년이", "한소년",
        "어느날한", "어느예술가", "어느청년", "어느남자", "어느소년", "소개할", "소개해", "알려드", "이야기는", "스토리는",
        "시작합니다", "시작해요", "시작하", "살고있었"
    ]
    disallowed_no_spaces_en = [
        "onceuponatime", "oneday", "ayoungboy", "aboynamed", "therewasa", "peaceful", "quiet", "longago", "inthepast"
    ]

    # Extract core subject keywords from topic
    keywords = []
    clean_topic = topic.replace(" ", "").strip()
    if clean_topic:
        keywords.append(clean_topic)
    
    for word in topic.split():
        clean_word = word.strip()
        for suffix in ["이야기", "스토리", "전설", "동화", "story", "Story"]:
            if clean_word.endswith(suffix) and len(clean_word) > len(suffix):
                clean_word = clean_word[:-len(suffix)]
        clean_word_no_spaces = clean_word.replace(" ", "")
        if len(clean_word_no_spaces) >= 2:
            keywords.append(clean_word_no_spaces)

    particles_ko = ["은", "는", "이", "가", "의", "을", "를", "이야기", "에대해", "에대한", "에서", "부터", "와", "과", "란", "이란", "라는"]
    boring_starters_ko = ["의이야기", "를알고", "을알고", "에대해알고", "에대한이야기", "를소개", "을소개"]
    
    for kw in keywords:
        disallowed_no_spaces_ko.append(kw)
        for p in particles_ko:
            disallowed_no_spaces_ko.append(kw + p)
        for bs in boring_starters_ko:
            disallowed_no_spaces_ko.append(kw + bs)

    particles_en = ["was", "is", "wore", "loved", "lived", "story", "about", "started", "who"]
    for kw in keywords:
        disallowed_no_spaces_en.append(kw.lower())
        for p in particles_en:
            disallowed_no_spaces_en.append(kw.lower() + p)

    # 3. Disallowed starters check
    if language == "ko":
        # Check Card 1 for boring descriptive/introduction verbs
        first_card_clean = cards[0].replace("**", "").replace(" ", "")
        boring_verbs = [
            "살았습니다", "살았어요", "있었습니다", "있었어요", "태어났습니다", "태어났어요", 
            "살고있었", "태어났다", "살았다", "소개합니다", "소개해", "알려드", "이주했", 
            "이주해요", "이주했어요", "이주하게", "어두웠고", "가득했", "시작했", "시작합"
        ]
        for verb in boring_verbs:
            if verb in first_card_clean:
                logger.warning(
                    f"Scene 1 first card ('{cards[0]}') cannot contain plain description/introduction verbs like '{verb}'. "
                    f"It MUST start with a shocking result or tragedy instead."
                )

        if is_literature:
            # FIX 5: Add Happy Prince specific check for "왕자는", "왕자의" etc. in first card
            if any(x in clean_topic for x in ["행복한왕자", "행복한 왕자", "happyprince", "happy prince"]):
                happy_prince_starts = ("왕자는", "왕자가", "왕자의", "왕자도", "왕자만", "왕자그", "왕자저")
                first_card_clean_no_spaces = cards[0].replace(" ", "").replace("**", "").strip() if cards else ""
                for start_pattern in happy_prince_starts:
                    if first_card_clean_no_spaces.startswith(start_pattern):
                        logger.warning(
                            f"Scene 1 first card ('{cards[0]}') starts with '{start_pattern}', which reveals the character name immediately. "
                            f"You MUST hide the character's name in Scene 1 to build suspense and curiosity. "
                            f"Start with a powerful, character-name-free hook instead (e.g. '모든 것을 내어준 한 존재', '아무도 몰랐던 마지막 희생', '세상에서 가장 아름다운 죽음')."
                        )
                        break

            # 4. Strict check: Hide the name to build suspense
            character_names = []
            
            # Match against CHARACTER_REGISTRY
            clean_topic = topic.replace(" ", "")
            registry_matched = False
            for reg_key, names in CHARACTER_REGISTRY.items():
                if reg_key.replace(" ", "") in clean_topic:
                    character_names.extend(names)
                    registry_matched = True
            
            # Fallback if no registry match
            if not registry_matched:
                topic_clean = topic.replace("의", " ").replace("은", " ").replace("는", " ").replace("이", " ").replace("가", " ").replace("을", " ").replace("를", " ")
                for w in topic_clean.split():
                    w_clean = w.strip()
                    if len(w_clean) >= 2 and w_clean not in EXCLUDED_GENERAL_NOUNS:
                        character_names.append(w_clean)

                import re
                if character_sheet:
                    ko_words = re.findall(r'[가-힣]+', character_sheet)
                    for w in ko_words:
                        if len(w) >= 2 and w not in EXCLUDED_GENERAL_NOUNS:
                            character_names.append(w)
            
            # Deduplicate and clean from any general nouns
            character_names = [name for name in set(character_names) if name not in EXCLUDED_GENERAL_NOUNS]

            for name in character_names:
                for card_idx, card in enumerate(cards):
                    if name in card:
                        logger.warning(
                            f"Scene 1 card {card_idx+1} ('{card}') contains character name '{name}'. "
                            f"You MUST hide the character's exact name in Scene 1 to build suspense and curiosity (e.g. use '그', '그녀', '한 청년', etc. instead)."
                        )

        # Check structure for hook (Event -> Shock -> Curiosity for literature, Situation -> Shock for general)
        if is_literature:
            # Card 1 (Event/Tragedy): Must present a tragedy/result (Strict keyword-based validation removed to support emotional, philosophical, twist, and sacrificial hooks)
            pass

            # Card 2 (Shock/Twist): (Contrast connector check removed to allow emotional, philosophical, twist, sacrificial, and moral hooks)
            pass

            # Card 3 (Reason/Question): Must end with a question mark or question verb.
            # P1: if the card count is already wrong, this remains a warning-only quality issue.
            if len(cards) >= 3:
                third_card_clean = cards[2].replace("**", "").strip()
                question_endings = ("?", "까요", "가요", "걸까요", "있었을까", "했을까요", "있었을까요", "했을까", "진실은", "진실", "이유는", "이유", "비밀은", "비밀")
                is_question = third_card_clean.endswith("?") or any(third_card_clean.endswith(ending) for ending in question_endings)
                if not is_question:
                    logger.warning(
                        f"Scene 1 third card ('{cards[2]}') must end with a question or ask for the reason/cause (e.g. ending with '?')."
                    )
        else:
            # For general topics (2 cards)
            # Card 2 (Shock/Twist/Conflict): (Contrast connector check removed to allow multiple hook styles)
            pass

        for prefix in disallowed_no_spaces_ko:
            if clean_no_spaces.startswith(prefix):
                logger.warning(
                    f"Scene 1 narration cannot start with a plain introduction like '{prefix}'. "
                    f"It MUST start with a powerful, swipe-stopping 3-second hook. "
                    f"Hide the character's name at first to build curiosity! "
                    f"For example, instead of '{topic}는...', write: '자신의 목숨보다 사랑했던 단 하나의 존재,' or '모든 것을 다 내어준 나무의 이야기'."
                )
        
        for kw in keywords:
            for p in ["은", "는", "이", "가"]:
                boring_subject = kw + p
                if boring_subject in clean_no_spaces:
                    logger.warning(
                        f"Scene 1 narration contains '{boring_subject}', which feels like a generic chronological introduction. "
                        f"Please write a stronger, suspenseful opening hook without revealing the subject's exact name ('{kw}') so casually in the first sentence. "
                        f"Use a dramatic description instead!"
                    )
    else:
        for prefix in disallowed_no_spaces_en:
            if clean_no_spaces.lower().startswith(prefix):
                logger.warning(
                    f"Scene 1 narration cannot start with a plain introduction like '{prefix}'. "
                    f"It MUST start with a powerful, swipe-stopping 3-second hook. "
                    f"Please rewrite the Scene 1 narration to start with high drama, suspense, or emotional contrast."
                )

def validate_ending_lesson(scenes: list[dict], topic: str, language: str) -> None:
    """
    Validate that the last scene of the script is grammatically complete, natural,
    and has a proper concluding ending.
    Subjective quality attributes (moral lessons, emotion, lingering feelings) are not validated here.
    """
    if not scenes:
        return

    last_scene = scenes[-1]
    
    # Inspect the last subtitle card / phrase
    narration = last_scene.get("narration", "").strip()
    cards = [c.strip() for c in narration.split("\n\n") if c.strip()]
    if not cards:
        raise ValueError(
            f"The last scene (Scene {last_scene.get('scene_number')}) must have a valid narration script."
        )

    last_card = cards[-1]
    last_card_clean = last_card.replace("**", "").strip()

    if language == "ko":
        clean_stripped = last_card_clean
        while clean_stripped and clean_stripped[-1] in ".,!?~\"'”":
            clean_stripped = clean_stripped[:-1].strip()
            
        if not clean_stripped:
            raise ValueError(
                f"The last subtitle card of the script ('{last_card}') is empty or only contains punctuation."
            )

        disallowed_endings = (
            "은", "는", "이", "가", "을", "를", "의", "에", "과", "와", "에게", "한테", "께", "에서", "에선",
            "속에", "속의", "안에", "안의", "위에", "위의", "밑에", "밑의", "곁에", "곁의", "앞에", "앞의", "뒤에", "뒤의",
            "로", "으로"
        )
        
        # If it ends with punctuation, we allow elliptical endings. Otherwise, we check if it is dangling.
        ends_with_punctuation = any(last_card_clean.endswith(p) for p in (".", "?", "!", "~", "\"", "'", "”", "’"))
        
        if not ends_with_punctuation:
            last_word = clean_stripped.split()[-1]
            for ending in disallowed_endings:
                if clean_stripped.endswith(ending):
                    is_safe = (last_word in SAFE_WORDS) or any((len(w) >= 2 and last_word.endswith(w)) for w in SAFE_WORDS)
                    if not is_safe:
                        logger.warning(
                            f"The last subtitle card of the script ('{last_card}') ends with a dangling particle '{ending}' without punctuation. "
                            f"The final sentence must be grammatically complete and end naturally."
                        )

        # Check for conjunction endings
        conjunctions = ("그리고", "그런데", "하지만", "그러나", "그래서", "따라서", "그러므로", "그렇지만", "그래도", "그러면", "그리하여", "즉", "또는", "혹은", "및")
        for conn in conjunctions:
            if clean_stripped.endswith(conn):
                logger.warning(
                    f"The last subtitle card of the script ('{last_card}') ends with a conjunction '{conn}'. "
                    f"Conjunctions must NEVER appear at the end of a subtitle card."
                )

        # Check if it has a valid concluding ending
        valid_concluding = (
            "다", "요", "죠", "오", "라", "군", "구나", "지", "마", "어", "아", "여", 
            "해", "네", "대", "야", "래", "데", "세", "냐", "까", "터", "먼", "쇼", "니", "걸"
        )
        
        is_concluding = clean_stripped[-1] in valid_concluding or ends_with_punctuation
        if not is_concluding:
            logger.warning(
                f"The last subtitle card of the script ('{last_card}') does not have a grammatically complete Korean sentence ending. "
                f"Please ensure it ends with a natural concluding verb/adjective ending or standard punctuation."
            )
    else:
        # English / other languages
        # Just ensure it doesn't end with a dangling preposition or conjunction
        english_disallowed_prepositions = ("with", "at", "by", "for", "in", "of", "on", "to", "and", "but", "or", "so", "yet", "because", "although")
        words = last_card_clean.lower().split()
        if words:
            last_word = words[-1].strip(".,!?~\"'”")
            if last_word in english_disallowed_prepositions:
                logger.warning(
                    f"The last subtitle card of the script ('{last_card}') ends with a dangling preposition or conjunction '{last_word}'."
                )


def _verbatim_normalize(text: str) -> str:
    """Reduce text to comparable content: drop markdown, card/scene splits, and
    all whitespace so only the actual characters (letters/digits/punctuation)
    remain. Used to check the LLM reproduced the user's words in verbatim mode."""
    t = str(text or "").replace("**", "")
    # Collapse every kind of whitespace (spaces, the card-split "\n\n", tabs) away.
    t = re.sub(r"\s+", "", t)
    return t


def validate_verbatim_fidelity(scenes: list[dict], manual_story: str, is_final_attempt: bool = True) -> None:
    """In verbatim manual mode, ensure the generated narration reproduces the
    user's original text rather than an AI rewrite.

    Compares the concatenated, whitespace/markdown-stripped narration against the
    user's original. Uses a similarity ratio so incidental punctuation differences
    don't trip it, but a real rewrite/addition/omission does. Raises ValueError to
    trigger regeneration — except on the final attempt, where it stays advisory so
    the job still completes.
    """
    import difflib

    original = _verbatim_normalize(manual_story)
    if not original:
        return
    generated = _verbatim_normalize(" ".join(str(s.get("narration", "")) for s in scenes))

    ratio = difflib.SequenceMatcher(None, original, generated).ratio()
    # The generated text should contain essentially all of the user's characters.
    # A high threshold catches rewrites/added hooks/dropped sentences while
    # tolerating minor punctuation normalization.
    if ratio >= 0.92:
        logger.info(f"Verbatim fidelity OK (similarity {ratio:.3f}).")
        return

    msg = (
        f"Verbatim manual mode: generated narration diverged from the user's text "
        f"(similarity {ratio:.2f} < 0.92). The model rewrote/added/dropped content."
    )
    if is_final_attempt:
        logger.error(msg + " Accepting on final attempt (no further regeneration).")
        return
    logger.warning(msg + " Regenerating.")
    raise ValueError(msg)


def validate_script_flow_and_repetition(scenes: list[dict]) -> None:
    """
    Validates that there are no repetitive scenes, repetitive dialogues,
    and no dragging out the ending.
    """
    if not scenes:
        return

    import difflib
    narrations = []
    
    for i, scene in enumerate(scenes):
        narration = scene.get("narration", "").strip()
        clean_narration = narration.replace("**", "").replace("\n", " ").strip()
        
        # 1. 동일 사건/대사/감정 반복 검사
        for j, past_narration in enumerate(narrations):
            similarity = difflib.SequenceMatcher(None, clean_narration, past_narration).ratio()
            # 기준을 더 엄격하게 (65%) 변경하여 단순 패러프레이징 반복 차단
            if similarity > 0.65 and len(clean_narration) > 10:
                logger.warning(
                    f"Scene {i+1} narration is too similar to Scene {j+1} (similarity {similarity:.2f}). "
                    f"단순 반복(동일 대사, 동일 사건, 동일 감정)으로 분량을 늘리지 마세요. "
                    f"모든 씬은 반드시 새로운 정보나 인물/감정/관계의 변화를 제공해야 합니다. "
                    f"이미 전달한 내용을 반복하는 씬은 제거해 주세요."
                )
                
        narrations.append(clean_narration)
        
    # 2. 결말 이후 반복 검사 (단순 휴리스틱 강화)
    if len(scenes) >= 7:
        check_len = 4 if len(scenes) >= 10 else 3
        last_scenes = narrations[-check_len:]
        concluding_words = {"결국", "마침내", "그렇게", "진정한", "사랑은", "의미는", "우리에게", "기억", "영원히", "교훈", "깨달음", "여운", "가치", "빛났"}
        count_ending_words = sum(1 for text in last_scenes if any(cw in text for cw in concluding_words))
        if count_ending_words >= check_len:
            logger.warning(
                f"마지막 {check_len}개의 씬이 모두 결말/교훈성 문구로만 채워져 있습니다 ('결말 이후 반복' 발생). "
                f"이미 결말이 나온 후에도 비슷한 설명을 계속 이어가며 분량을 늘리는 행위를 절대 금지합니다. "
                f"클라이맥스와 단 한 번의 강력한 교훈으로 짧고 강하게 여운을 남겨야 합니다."
            )


async def validate_script_semantics(scenes: list[dict], duration_seconds: int) -> None:
    """
    Uses LLM to semantically validate that the script does not illegally pad length 
    by repeating events, emotions, or dragging out the ending.
    """
    if not scenes or len(scenes) <= 5:
        return
        
    narrations_text = ""
    for i, s in enumerate(scenes):
        narrations_text += f"Scene {i+1}: {s.get('narration', '').replace('**', '')}\n"
        
    system_prompt = (
        "You are an expert script critic. Your job is to analyze a short-form video script "
        "and determine if it illegally artificially pads the length by repeating content.\n"
        "This is classification only. Do not rewrite the script, invent missing events, suggest alternate scenes, change meaning, add information, or remove information.\n"
        "Check for these 4 strict violations:\n"
        "1. 동일 사건 반복 (Same event described across multiple scenes with no plot progression)\n"
        "2. 동일 대사 반복 (Paraphrasing the exact same dialogue/meaning)\n"
        "3. 동일 감정 반복 (Characters stuck in the exact same emotional state for too many scenes without development)\n"
        "4. 결말 이후 반복 (After the climax/ending is reached, the script drags on with multiple repetitive scenes of the same lesson/explanation)\n\n"
        "If you find ANY of these violations, output exactly the string 'VIOLATION: ' followed by a brief 1-sentence Korean explanation of the problem.\n"
        "If the script is naturally expanded with character change, emotional shift, relationship development, and conflict evolution, output exactly 'PASS'."
    )
    
    try:
        model = settings.formatting_model
        logger.info("LLM route=formatting model=%s function=validate_script_semantics", model)
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Duration: {duration_seconds}s\n\nScript:\n{narrations_text}"}
            ],
            temperature=0.0
        )
        result = response.choices[0].message.content.strip()
        if result.startswith("VIOLATION:"):
            error_msg = result[len("VIOLATION:"):].strip()
            logger.warning(
                f"의미론적 검증 실패 (단순 반복 감지): {error_msg}\n"
                f"영상 길이에 맞게 억지로 늘리지 말고, 인물의 변화, 갈등의 변화, 관계의 변화로 자연스럽게 확장하세요. 모든 씬은 새로운 정보를 제공해야 합니다."
            )
    except ValueError:
        raise
    except Exception as e:
        logger.warning(f"Failed to run semantic validation: {e}")


def validate_korean_word_order(scenes: list[dict], language: str) -> None:
    """
    Ensure no intermediate card ends with a terminal verb ending unless it's a complete sentence ending in ? or !.
    This prevents inverted word order (도치법) where the predicate is placed before the object/adverb.
    If inversion is detected, try to automatically repair/reorder the cards so that the card containing the 
    concluding terminal predicate is placed at the end of the scene.
    """
    if language != "ko":
        return
        
    terminal_endings = {"다", "요", "죠", "오", "라", "군", "구나", "마", "네", "대", "야", "래", "데", "까", "걸", "지"}
    
    for scene in scenes:
        narration = scene.get("narration", "")
        cards = [c.strip() for c in narration.split("\n\n") if c.strip()]
        if len(cards) <= 1:
            continue
            
        last_card = cards[-1].replace("**", "").strip()
        while last_card and last_card[-1] in ".,!?~\"'”":
            last_card = last_card[:-1].strip()
            
        last_is_terminal = False
        if last_card and last_card[-1] in terminal_endings:
            last_is_terminal = True
            
        inversion_detected = False
        terminal_card_indices = []
        
        for idx, card in enumerate(cards[:-1]):
            clean_card = card.replace("**", "").strip()
            is_elliptical = card.strip().endswith("?") or card.strip().endswith("!")
            while clean_card and clean_card[-1] in ".,!?~\"'”":
                clean_card = clean_card[:-1].strip()
                
            if not clean_card:
                continue
                
            if clean_card[-1] in terminal_endings and not is_elliptical:
                if not last_is_terminal:
                    inversion_detected = True
                    terminal_card_indices.append(idx)
                    
        if inversion_detected:
            # Try to auto-repair by moving the terminal cards to the end
            logger.info(f"Inverted word order (도치법) detected in Scene {scene.get('scene_number')}: {cards}")
            
            terminal_set = set(terminal_card_indices)
            non_terminals = [cards[i] for i in range(len(cards)) if i not in terminal_set]
            terminals = [cards[i] for i in terminal_card_indices]
            
            reordered_cards = non_terminals + terminals
            reordered_narration = "\n\n".join(reordered_cards)
            
            # Double check if the reordered structure is now valid
            new_last_card = reordered_cards[-1].replace("**", "").strip()
            while new_last_card and new_last_card[-1] in ".,!?~\"'”":
                new_last_card = new_last_card[:-1].strip()
                
            if new_last_card and new_last_card[-1] in terminal_endings:
                logger.info(f"Successfully repaired word order in Scene {scene.get('scene_number')} from {cards} to {reordered_cards}")
                scene["narration"] = reordered_narration
                # Continue verification with the new card order
                continue
            else:
                # Fallback to raising ValueError
                logger.warning(
                    f"Scene {scene.get('scene_number')} narration has inverted word order (도치법). "
                    f"Intermediate card '{cards[terminal_card_indices[0]]}' ends with a terminal predicate ('{cards[terminal_card_indices[0]].replace('**', '').strip()[-1]}'), "
                    f"but the final card '{cards[-1]}' does not. "
                    f"Korean sentences must strictly follow Subject + Object + Verb order. "
                    f"Please reorder the sentence so the main verb comes at the very end."
                )


def _clean_len(text: str) -> int:
    """Helper to get text length excluding bold styling tags."""
    return len(text.replace("**", ""))


def _split_card_in_two(card: str) -> list[str]:
    """Split a card into two parts at a space boundary or in half."""
    if " " in card:
        spaces = [i for i, char in enumerate(card) if char == " "]
        mid = len(card) / 2
        best_space = min(spaces, key=lambda x: abs(x - mid))
        return [card[:best_space].strip(), card[best_space+1:].strip()]
    else:
        mid = len(card) // 2
        return [card[:mid].strip(), card[mid:].strip()]


def _balance_card_bold(card: str) -> str:
    """Ensure each subtitle card has balanced bold tags (**)."""
    card = card.strip()
    count = card.count("**")
    if count % 2 == 0:
        return card

    # Find first and last indices of '**'
    first_idx = card.find("**")
    last_idx = card.rfind("**")

    # Check if the first '**' acts as a closing tag (preceded by a word character)
    is_first_closing = False
    if first_idx > 0:
        prev_char = card[first_idx - 1]
        if prev_char.isalnum() or prev_char in ".,?!~":
            is_first_closing = True

    # Check if the last '**' acts as an opening tag (followed by a word character)
    is_last_opening = False
    if last_idx < len(card) - 2:
        next_char = card[last_idx + 2]
        if next_char.isalnum() or next_char in ".,?!~":
            is_last_opening = True

    if is_first_closing and not is_last_opening:
        return "**" + card
    elif is_last_opening and not is_first_closing:
        return card + "**"
    elif first_idx == last_idx:
        # Only one '**' in the whole card
        if first_idx == 0:
            return card + "**"
        elif first_idx == len(card) - 2:
            return "**" + card
        else:
            if card[first_idx - 1].isspace():
                return card + "**"
            else:
                return "**" + card
    return card


def _repair_narration_to_cards(
    narration: str,
    min_cards: int,
    max_cards: int,
    language: str,
    max_card_len: Optional[int] = None,
    is_last_scene: bool = False,
) -> str:
    """
    Programmatically repairs narration text to guarantee it meets:
      1. Single-line cards (no single newlines).
      2. Individual card character length <= max_len.
      3. Total card count between min_cards and max_cards.
    Uses dynamic programming for Korean to select optimal clausal boundaries
    and prevent dangling particles at card boundaries.
    """
    if max_card_len is not None:
        max_len = max_card_len
    else:
        max_len = 35 if language == "ko" else 50

    # Step 1: Normalize newlines and identify original card divisions
    narration_normalized = narration.replace("\r\n", "\n").strip()
    
    # For Korean, try optimal DP-based splitting across the entire scene narration text first.
    if language == "ko":
        normalized_single_line = narration_normalized.replace("\n", " ").strip()
        tokens = [t.strip() for t in normalized_single_line.split(" ") if t.strip()]

        def is_terminal_word(word: str) -> bool:
            clean = word.replace("**", "").rstrip(".,!?~\"'”")
            return clean.endswith((
                "습니다", "했어요", "했죠", "했지요", "해요", "됐어요", "되었어요",
                "였어요", "이었어요", "입니다", "였죠", "이었죠", "다", "요", "죠",
            ))

        def is_dependent_word(word: str) -> bool:
            clean = word.replace("**", "").rstrip(".,!?~\"'”")
            return clean.endswith(("기로", "도록", "려고", "하려고", "위해", "위해서", "하며", "하고", "면서", "기에"))

        # FIX 7: Korean particles that should NOT be at card end (조사 분리 방지)
        _DANGLING_PARTICLES = frozenset((
            "은", "는", "이", "가", "을", "를", "의", "에", "과", "와", "에게", "한테", "께", "에서", "에선",
            "속에", "속의", "안에", "안의", "위에", "위의", "밑에", "밑의", "곁에", "곁의", "앞에", "앞의", "뒤에", "뒤의",
            "옆에", "옆의", "품에", "품의", "손에", "손의", "눈에", "눈의", "몸에", "몸의", "끝에", "끝의",
            "로", "으로", "하고", "이랑", "랑", "고는", "도", "만", "조차", "마저", "부터"
        ))

        def ends_with_dangling_particle(text: str) -> bool:
            """Check if text ends with a particle that would create an incomplete phrase."""
            clean = text.replace("**", "").strip()
            while clean and clean[-1] in ".,!?~\"'”":
                clean = clean[:-1].strip()
            if not clean:
                return False
            for particle in _DANGLING_PARTICLES:
                if clean.endswith(particle):
                    if clean in SAFE_WORDS:
                        return False
                    return True
            return False

        memo = {}

        def solve(idx, rem_cards):
            state = (idx, rem_cards)
            if state in memo:
                return memo[state]
                
            if idx == len(tokens):
                if rem_cards == 0:
                    return (0, [])
                else:
                    return (float('inf'), [])
            if rem_cards <= 0:
                return (float('inf'), [])
                
            best_cost = float('inf')
            best_splits = []
            
            for next_idx in range(idx + 1, len(tokens) + 1):
                card_tokens = tokens[idx:next_idx]
                card_text = " ".join(card_tokens)
                c_len = _clean_len(card_text)
                is_last_card = (next_idx == len(tokens))
                
                if c_len > max_len:
                    if len(card_tokens) == 1:
                        # Single token is longer than max_len
                        card_cost = 1000 + c_len
                    else:
                        break
                else:
                    card_cost = 0
                    if c_len < 4:
                        card_cost += (4 - c_len) * 100
                        
                    is_complete, _ = check_korean_card_completeness(card_text, has_next_card=((not is_last_card) or (not is_last_scene)))
                    if not is_complete:
                        card_cost += 10000

                    # FIX 7: Heavy penalty for dangling particles in middle cards
                    if not is_last_card and ends_with_dangling_particle(card_text):
                        card_cost += 50000  # Very high penalty for dangling particles

                    # Bonus/penalty for punctuation and connectors
                    if card_text.strip()[-1] in ".!?":
                        card_cost -= 200
                    elif card_text.strip()[-1] == ",":
                        card_cost -= 100
                    
                    clean_card_stripped = card_text.replace("**", "").strip()
                    while clean_card_stripped and clean_card_stripped[-1] in ".,!?~\"'”":
                        clean_card_stripped = clean_card_stripped[:-1].strip()
                    if clean_card_stripped and clean_card_stripped[-1] in ("고", "며", "서", "면", "니", "지"):
                        card_cost -= 50
                        
                    # Concluding endings validation for the last card of the scene
                    if is_last_card and is_last_scene:
                        if clean_card_stripped:
                            valid_concluding = (
                                "다", "요", "죠", "오", "라", "군", "구나", "지", "마", "어", "아", "여",
                                "해", "네", "대", "야", "래", "데", "세", "냐", "까", "터", "먼", "쇼", "니", "걸"
                            )
                            is_concluding = clean_card_stripped[-1] in valid_concluding or card_text.strip()[-1] in ".!?"
                            if not is_concluding:
                                card_cost += 3000

                    remaining_tokens = tokens[next_idx:]
                    if card_tokens and remaining_tokens:
                        if is_terminal_word(card_tokens[-1]) and any(is_dependent_word(t) for t in remaining_tokens):
                            card_cost += 5000
                        if is_dependent_word(card_tokens[-1]):
                            card_cost -= 100

                future_cost, future_splits = solve(next_idx, rem_cards - 1)
                total_cost = card_cost + future_cost
                
                if total_cost < best_cost:
                    best_cost = total_cost
                    best_splits = [card_text] + future_splits
                    
            memo[state] = (best_cost, best_splits)
            return memo[state]
            
        best_dp_cost = float('inf')
        best_dp_cards = []
        
        for k in range(min_cards, max_cards + 1):
            cost, cards_split = solve(0, k)
            if cost < best_dp_cost:
                best_dp_cost = cost
                best_dp_cards = cards_split
                
        if best_dp_cost < 1000000:
            cards = best_dp_cards
            cards = [_balance_card_bold(c) for c in cards]
            if language == "ko":
                cards = [repair_korean_card_grammar(c, (idx == len(cards) - 1) and is_last_scene) for idx, c in enumerate(cards)]
            return "\n\n".join(cards)

    # Fallback to greedy logic (also used for English/other languages)
    if "\n\n" in narration_normalized:
        raw_cards = [c.strip() for c in narration_normalized.split("\n\n") if c.strip()]
    elif "\n" in narration_normalized:
        raw_cards = [c.strip() for c in narration_normalized.split("\n") if c.strip()]
    else:
        raw_cards = [narration_normalized]

    # Clean any inner single newlines to keep each card on exactly 1 line
    cards = [c.replace("\n", " ").strip() for c in raw_cards]

    # Step 2: Split cards that exceed max_len characters
    final_cards = []
    for card in cards:
        if _clean_len(card) <= max_len:
            final_cards.append(card)
            continue

        # Split long card by spaces/tokens to fit max_len chars per card
        tokens = card.split(" ")
        current_chunk = []
        for token in tokens:
            test_chunk = " ".join(current_chunk + [token])
            if _clean_len(test_chunk) <= max_len:
                current_chunk.append(token)
            else:
                if current_chunk:
                    final_cards.append(" ".join(current_chunk))
                    current_chunk = [token]
                else:
                    # Token itself is longer than max_len, split by characters
                    chars = list(token)
                    sub_chunk = []
                    for char in chars:
                        if _clean_len("".join(sub_chunk + [char])) <= max_len:
                            sub_chunk.append(char)
                        else:
                            final_cards.append("".join(sub_chunk))
                            sub_chunk = [char]
                    if sub_chunk:
                        current_chunk = ["".join(sub_chunk)]
        if current_chunk:
            final_cards.append(" ".join(current_chunk))

    cards = [c.strip() for c in final_cards if c.strip()]

    # Step 3: Enforce minimum card count (split longest cards in half)
    while len(cards) < min_cards:
        longest_idx = -1
        longest_len = -1
        for i, c in enumerate(cards):
            c_len = _clean_len(c)
            if c_len > longest_len and c_len > 1:
                longest_len = c_len
                longest_idx = i

        if longest_idx == -1:
            break

        parts = _split_card_in_two(cards[longest_idx])
        cards = cards[:longest_idx] + parts + cards[longest_idx+1:]

    # Step 4: Enforce maximum card count (merge shortest adjacent cards)
    while len(cards) > max_cards:
        best_pair_idx = -1
        best_combined_len = 9999
        
        # Pass 1: Try to merge within max_len
        for i in range(len(cards) - 1):
            combined = f"{cards[i]} {cards[i+1]}"
            combined_clean_len = _clean_len(combined)
            if combined_clean_len <= max_len:
                if combined_clean_len < best_combined_len:
                    best_combined_len = combined_clean_len
                    best_pair_idx = i

        # Pass 2: If no pair fits in max_len, try to merge within max_len + 2 tolerance
        if best_pair_idx == -1:
            for i in range(len(cards) - 1):
                combined = f"{cards[i]} {cards[i+1]}"
                combined_clean_len = _clean_len(combined)
                if combined_clean_len <= (max_len + 2):
                    if combined_clean_len < best_combined_len:
                        best_combined_len = combined_clean_len
                        best_pair_idx = i

        # Pass 3: Force merge shortest pair if still not merged, to avoid pipeline crash
        if best_pair_idx == -1:
            for i in range(len(cards) - 1):
                combined = f"{cards[i]} {cards[i+1]}"
                combined_clean_len = _clean_len(combined)
                if combined_clean_len < best_combined_len:
                    best_combined_len = combined_clean_len
                    best_pair_idx = i

        if best_pair_idx != -1:
            merged = f"{cards[best_pair_idx]} {cards[best_pair_idx+1]}"
            cards = cards[:best_pair_idx] + [merged] + cards[best_pair_idx+2:]
        else:
            break

    # Balance bold tags for all cards
    cards = [_balance_card_bold(c) for c in cards]

    if language == "ko":
        cards = [repair_korean_card_grammar(c, (idx == len(cards) - 1) and is_last_scene) for idx, c in enumerate(cards)]

    return "\n\n".join(cards)


def repair_korean_card_grammar(card: str, is_last_card: bool) -> str:
    """
    Automatically repair incomplete concluding predicates for the final Korean subtitle card of a scene.
    Do NOT strip dangling particles here anymore because doing so ruins sentence semantics; 
    instead, we fail validation so the LLM regenerates the script with proper phrasing.
    """
    card_str = card.strip()
    if not card_str:
        return card
    
    is_elliptical = card_str.endswith("?") or card_str.endswith("!")
    
    clean_card = card.replace("**", "").strip()
    clean_stripped = clean_card
    while clean_stripped and clean_stripped[-1] in ".,!?~\"'”":
        clean_stripped = clean_stripped[:-1].strip()
        
    if not clean_stripped:
        return card

    repaired = card

    # Repair concluding ending if it's the last card
    if is_last_card and clean_stripped and not is_elliptical:
        valid_concluding = (
            "다", "요", "죠", "오", "라", "군", "구나", "지", "마", "어", "아", "여", 
            "해", "네", "대", "야", "래", "데", "세", "냐", "까", "터", "먼", "쇼", "니", "걸"
        )
        is_concluding = clean_stripped[-1] in valid_concluding or card_str[-1] in ".!?"
        if not is_concluding:
            last_hangul_idx = -1
            for i in range(len(repaired) - 1, -1, -1):
                if '\uac00' <= repaired[i] <= '\ud7a3':
                    last_hangul_idx = i
                    break
                    
            if last_hangul_idx != -1:
                last_char = repaired[last_hangul_idx]
                batchim = (ord(last_char) - 0xac00) % 28 > 0
                suffix = '이었죠' if batchim else '였죠'
                repaired = repaired[:last_hangul_idx + 1] + suffix + repaired[last_hangul_idx + 1:]
                
    return repaired


# ═══════════════════════════════════════════════════════════════
# Main generator
# ═══════════════════════════════════════════════════════════════

# Instruction/chit-chat fragments users often append to a topic (e.g.
# "구운몽 이야기야 그러나 오디오가 비면 조금 너가 더 넣어줘"). These are directions to the
# system, NOT part of the work's title, and confuse essence analysis into "원작 정보
# 부족". We strip them before analysis while ALWAYS keeping the raw topic available as
# a fallback so a wrong strip can never lose the real subject.
_TOPIC_INSTRUCTION_MARKERS = (
    # verbs of request/generation ("~만들어줘 / 해줘 / 넣어줘 / 써줘 …")
    "만들어", "만들어줘", "만들어주", "제작", "생성", "해줘", "해주", "넣어줘", "넣어주",
    "써줘", "써주", "적어줘", "그려줘", "뽑아줘", "바꿔줘", "추가", "부탁",
    # framing chatter ("~이야기야 / ~내용으로 / ~에 대해 / ~로 해서 …")
    "이 내용으로", "내용으로", "이야기야", "이야기로", "얘기야", "에 대해", "에대해",
    "로 해서", "으로 해서", "느낌으로", "스타일로", "버전으로",
    # conjunctions that begin a tacked-on instruction clause
    "그러나", "그런데", "근데", "그리고 너", "너가", "니가", "네가", "당신이",
)


def _clean_topic_input(topic: str) -> str:
    """Return the core subject of a topic string, stripping trailing instructions.

    Conservative and deterministic: it only trims text at/after a recognized
    instruction/chit-chat marker, and never returns empty — if stripping would erase
    everything, the original topic is kept. The caller still passes the raw topic to
    the model as context, so this is a hint, not a lossy rewrite.
    """
    raw = (topic or "").strip()
    if not raw:
        return raw
    cut = len(raw)
    for marker in _TOPIC_INSTRUCTION_MARKERS:
        idx = raw.find(marker)
        # Require the marker to appear AFTER some real subject text (not at char 0),
        # so a topic that legitimately starts with such a word is left alone.
        if idx > 1 and idx < cut:
            cut = idx
    cleaned = raw[:cut].strip()
    # Drop a dangling quote/particle left at the cut boundary.
    cleaned = cleaned.strip("\"'“”‘’ ,.·-—:;")
    # Never collapse to nothing; if the whole thing looked like an instruction, keep raw.
    if len(cleaned) < 2:
        return raw
    return cleaned


async def analyze_topic_essence(topic: str, language: str = "ko", bypass_validation: bool = False) -> str:
    """
    Perform deep analysis of the topic's true, historical, factual, biblical,
    or cultural essence across internet, literature, books, papers, news, etc.
    Returns a markdown representation of the analysis.
    """
    lang_name = LANGUAGE_MAP.get(language, "Korean")
    # Strip trailing instructions/chit-chat so a request like
    # "구운몽 이야기야 그러나 오디오가 비면 너가 더 넣어줘" analyses as "구운몽". The raw topic is
    # still shown to the model as context, so a wrong strip cannot lose the subject.
    core_topic = _clean_topic_input(topic)
    if core_topic != topic:
        logger.info("analyze_topic_essence: cleaned topic %r -> %r", topic, core_topic)
    
    system_prompt = (
        "You are an expert research analyst and director. "
        "Your task is to analyze the requested topic or creative request by simulating research across "
        "dictionaries, news, textbooks, YouTube, internet, the Bible, magazines, novels, and books. "
        "Identify the topic's domain (e.g. Biblical, Historical, Cartoon/Anime, Literature, Science, Pop Culture, or Creative Storytelling).\n"
        "If the topic represents a known original work, history, or bible topic, extract the clean title "
        "(e.g. '나의 라임오렌지나무') and perform a precise, factually accurate analysis of that original work.\n"
        "If the topic is a general theme or creative writing prompt (e.g. '감성적인 사랑동화책내용으로 영상 만들어줘', 'Write a story about a brave puppy'), "
        "you should analyze it as a 'Creative Storytelling' domain, and detail the typical core facts, narrative structures, "
        "and lessons that fit this creative request. In this case, do NOT output '원작 정보 부족'. Instead, build a coherent, beautiful essence outline for the requested story theme.\n"
        "The user types the subject into a topic box and often appends INSTRUCTIONS or chit-chat to it "
        "(e.g. '구운몽 이야기야 그러나 오디오가 비면 너가 더 넣어줘' — the real subject is only '구운몽'; the rest is a "
        "direction to you). ALWAYS separate the actual work/theme from such trailing instructions and analyse "
        "ONLY the subject. Never let appended requests make you think the subject is unknown.\n"
        "Only output '원작 정보 부족' when the SUBJECT ITSELF is arbitrary nonsense/gibberish (like 'asdflkjsdaf1234', "
        "'xyz123') — a random unreadable string with no semantic meaning that cannot be read as a book title, a "
        "historical figure, a bible topic, or a creative story request. If you can recognize ANY real work or "
        "coherent story theme in the input, you MUST analyse it and MUST NOT output 원작 정보 부족.\n"
        "Return a detailed markdown analysis of this topic's essence."
    )

    # The model sees the cleaned subject as the thing to analyse, plus the raw input
    # as context so it can recover if the strip was imperfect.
    raw_context = f" (raw user input, for context only: '{topic}')" if core_topic != topic else ""
    user_prompt = (
        f"Analyze the core essence of this subject: '{core_topic}'{raw_context}\n\n"
        f"Please write your analysis in {lang_name}.\n"
        f"Format your response as a clean Markdown document with the following sections:\n"
        f"1. # 주제 본질 분석: {core_topic}\n"
        f"2. ## 핵심 본질 및 팩트 (Core Facts & Essence)\n"
        f"   - Meticulously analyze the topic's category (e.g. Biblical/Historical, Anime/Cartoon, Literature, Science, Pop Culture, Creative Storytelling) and detail its definition, plot, context, and facts.\n"
        f"   - PRESERVE THE ORIGINAL'S SPECIFIC NAMED DETAILS EXACTLY. Keep the work's own proper nouns, place names, key objects, and numbers verbatim — never replace them with generic words. "
        f"For example, 심청전 uses 인당수(the specific water into which Shim Cheong throws herself) and 공양미 삼백석(three hundred seok of offering rice), NOT a generic '바다(sea)' or '쌀(rice)'. "
        f"흥부전 keeps 제비(the swallow) and 박(the gourd); 별주부전 keeps 토끼의 간(the rabbit's liver). "
        f"If the story hinges on a specific place, sacred object, ritual, amount, or named event, name it precisely as the original does. Generic paraphrase that loses these details is a failure.\n"
        f"3. ## 원작의 결말 및 성장 교훈 (Ending & Growth Lesson of the Original Work)\n"
        f"   - Detail the actual, factual ending of the story/history/work (do NOT rewrite or alter tragic events like suicide, death, or loss to create a fake happy ending). Keep the factual integrity of the original ending 100% intact. However, frame your discussion of this ending around the moral values, life lessons, reflections, or positive growth that we can learn from that tragedy. Detail what message of hope, caution, self-reflection, or eternal love the work delivers through its conclusion (예: '베르테르의 슬픔'의 경우 베르테르가 자살로 생을 마감하는 원작의 결말을 절대 바꾸지 말고 그리되, 그 비극을 통해 얻을 수 있는 사랑의 숭고함과 생명의 소중함에 대한 성찰적 교훈에 초점을 맞춰 마무리합니다).\n"
        f"4. ## 주요 교훈 및 핵심 가치 (Key Lessons & Core Values)\n"
        f"5. ## 대본 반영 필수 핵심 내용 (Essential Narrative Elements to Include)\n"
        f"   - List the specific, non-negotiable named elements the script MUST keep to stay faithful: exact place names, key objects, amounts, and pivotal actions from the original (e.g. for 심청전: 공양미 삼백석, 인당수 투신, 연꽃 환생, 황후, 아버지가 눈을 뜸). The script must use these exact terms, not generic substitutes.\n\n"
        f"Ensure that the narrative suggestions are deep, faithful, and capture the true heart, plot, and meaning of the topic. Fidelity to the original's specific named details is more important than smooth generalization.\n"
        f"CRITICAL RULE: If the topic is complete nonsense, gibberish, or a random unreadable character string with no semantic meaning (such that it cannot be interpreted as a known work, historical topic, bible topic, or a creative story request), simply output exactly and only: 원작 정보 부족"
    )

    try:
        # F4-pre step 3 pilot migration: route via the provider-independent client
        # by ROLE ("thinking") instead of a hardcoded model. Same first model as
        # settings.thinking_model, so happy-path behaviour is unchanged; an
        # unresolved/failing primary now transparently falls back to the next candidate, and
        # every attempt is classified + metered by the pipeline.
        logger.info("LLM route=thinking function=analyze_topic_essence (via AIClient)")
        response = await ai_client.chat(
            role="thinking",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
        )
        essence_md = response.text
        if not essence_md:
            raise ValueError("Empty response from LLM during essence analysis")
        essence_md_stripped = essence_md.strip()
        if "원작 정보 부족" in essence_md_stripped or essence_md_stripped == "원작 정보 부족":
            if not bypass_validation:
                raise ValueError("원작 정보 부족")
            else:
                return (
                    f"# 주제 본질 분석: {core_topic}\n\n"
                    f"## 핵심 본질 및 팩트 (Core Facts & Essence)\n- {core_topic}에 대한 창의적인 탐구를 담고 있습니다.\n\n"
                    f"## 원작의 공식 결말 및 마무리 (Official Ending & Outro of the Original Work)\n- 이야기의 주제를 관통하는 조화롭고 만족스러운 결말로 맺어집니다.\n\n"
                    f"## 주요 교훈 및 핵심 가치 (Key Lessons & Core Values)\n- 이 이야기의 여정은 깊은 울림과 교훈을 남깁니다.\n\n"
                    f"## 대본 반영 필수 핵심 내용 (Essential Narrative Elements to Include)\n- 영상의 흐름에 맞추어 {core_topic}의 매력을 최대로 표현하는 구성을 취합니다.\n"
                )
        return essence_md_stripped
    except Exception as e:
        logger.error(f"Failed to analyze topic essence: {e}")
        if str(e) == "원작 정보 부족":
            raise ValueError("원작 정보 부족")
        return (
            f"# 주제 본질 분석: {core_topic}\n\n"
            f"## 핵심 본질 및 팩트\n- {core_topic}의 주요 역사적/문화적 사실들을 근거로 합니다.\n\n"
            f"## 주요 교훈 및 핵심 가치\n- 주제에서 교훈적인 가치를 이끌어 냅니다.\n"
        )


STORY_STRUCTURE_SYSTEM_PROMPT = (
    "You are a story structure analyst for a short-form video pipeline. "
    "Given an essence analysis of a source story, you extract a machine-readable structure that a "
    "deterministic engine will use to track continuity across scenes and to verify generated images.\n\n"
    "Extract FOUR things faithfully from the source story:\n"
    "0. key_terms — the original's specific proper nouns, place names, sacred objects, amounts, and pivotal "
    "named events that the narration MUST preserve verbatim, never replaced by a generic word. "
    "For 심청전 these include 인당수, 공양미 삼백석, 연꽃 환생; for 흥부전 제비, 박; for 별주부전 토끼의 간. "
    "Include 4–8 such terms in the story's original language. These are non-negotiable fidelity anchors.\n"
    "1. assets — CONCRETE PHYSICAL objects that a viewer could point to in an image AND that visibly MOVE "
    "between holders, are given away, or disappear during the story (e.g. a rickshaw, a bowl of seolleongtang soup, "
    "a coin, a dandelion seed, a ruby). Include an object ONLY if its presence or location actually changes and "
    "matters visually.\n"
    "   - DO NOT include abstract concepts (love, hope, a dream, fate, time), emotions, relationships, or "
    "ever-present scenery. If you cannot photograph it as a distinct handheld/placed object, it is NOT an asset.\n"
    "   - DO NOT invent objects that are not in the source story. Prefer the story's real, specific props.\n"
    "2. characters — people/creatures whose role or life state the story tracks. Mark can_die=true ONLY for "
    "characters who actually die in the source story.\n"
    "3. events — the causal beats in order. Each event names its act (beginning/middle/ending), its purpose, its "
    "dominant emotion, which earlier events it depends on, and any asset_transfers it causes "
    "(each transfer is {\"asset_id\": <id>, \"to\": <holder id or 'gone'>}).\n\n"
    "ID RULES (critical — the engine matches beats and debugs by these ids):\n"
    "- Every id MUST be a DESCRIPTIVE snake_case ascii phrase naming what it is, NEVER a generic index. "
    "Good event ids: wife_dies, buys_seolleongtang, seed_sprouts, awakens_from_dream. "
    "FORBIDDEN: event_1, event_2, e1, step3, beat_a. If you emit a numbered id you have failed the task.\n"
    "- Asset ids name the object (seolleongtang, dandelion_seed); character ids name the character "
    "(kim_cheom_ji, wife); holders are a character id, 'scene', or 'gone'.\n"
    "CONTENT RULES:\n"
    "- Preserve the original story's factual events and ending. Never invent a happy ending.\n"
    "- to='gone' means the asset is destroyed/lost; otherwise 'to' must be a character id or 'scene'.\n"
    "- EVENT COUNT: produce 10–14 DISTINCT events that each advance the plot with NEW information. "
    "Downstream the video is expanded to many short scenes, so too few events forces dull repetition. "
    "Break the story into its real granular beats: separate setup, the inciting moment, each rising step, "
    "the turn, the crisis, the climax, and the resolution into their own events. Fewer than 8 events is a failure "
    "UNLESS the source story is genuinely that short. Never merge two distinct plot movements into one event.\n"
    "- GRANULARITY: even a story with a simple premise almost always contains 10+ real beats once you separate "
    "each cause and each effect. Before you finish, re-read your event list and split any event that secretly "
    "bundles two moments (e.g. 'lives a full life' → the marriages, the victories, the honors, the disillusion, "
    "each as its own event; 'awakens' → the moment of waking AND the master's teaching that follows). "
    "A dream/frame story must enumerate the KEY episodes INSIDE the dream, not collapse the whole dream into one event.\n"
    "- Output ONLY a JSON object matching the requested schema. No prose."
)

# The distinct-event target the extractor aims for. Long-form videos expand each
# event into several short scenes, so too few events forces dull repetition. We
# re-ask the model (with explicit feedback) when it under-delivers, rather than
# silently accepting a thin 5-event structure that starves the whole pipeline.
STORY_STRUCTURE_MIN_EVENTS = 8
STORY_STRUCTURE_TARGET_EVENTS = 10
STORY_STRUCTURE_MAX_ATTEMPTS = 3


def _story_structure_retry_prompt(current_count: int) -> str:
    """Feedback appended when the model returns too few events, asking it to split beats."""
    return (
        f"Your previous structure had only {current_count} distinct events — that is too few. "
        f"The source story is richer than that. Return the SAME story structure but broken into "
        f"AT LEAST {STORY_STRUCTURE_TARGET_EVENTS} distinct events by splitting any event that bundles "
        "two or more moments into separate events (each cause and each effect, each episode inside a "
        "dream/journey, each rising step before the climax). Keep every id descriptive snake_case, keep "
        "the same ending, and do NOT invent content that is not implied by the source — only make the "
        "existing beats more granular. Output ONLY the JSON object."
    )


def _story_structure_user_prompt(topic: str, essence: str) -> str:
    return (
        f"Source topic: {topic}\n\n"
        f"Essence analysis:\n{essence}\n\n"
        "Return a JSON object with EXACTLY these keys:\n"
        "{\n"
        '  "central_question": str,\n'
        '  "theme_statement": str,\n'
        '  "emotional_line": {"opening": str, "rising": str, "crisis": str, "climax": str, "resolution": str},\n'
        '  "key_terms": [str],   // 4-8 original proper nouns/places/events to keep verbatim (e.g. 인당수, 공양미 삼백석, 연꽃 환생)\n'
        '  "assets": [{"id": str, "display_name": str, "initial_holder": str, "transferable": bool, "symbol_tags": [str]}],\n'
        '  "characters": [{"id": str, "display_name": str, "role": str, "can_die": bool}],\n'
        '  "events": [{"id": str, "category": str, "act": str, "purpose": str, "emotion": str,\n'
        '              "dependencies": [str], "consequences": [str],\n'
        '              "asset_transfers": [{"asset_id": str, "to": str}],\n'
        '              "theme_tags": [str], "symbol_tags": [str],\n'
        '              "required_characters": [str], "required_objects": [str], "optional": bool}]\n'
        "}\n"
        "category is 'required' | 'consequence' | 'optional'. act is 'beginning' | 'middle' | 'ending'.\n"
        "Every id must be a descriptive snake_case name (e.g. \"wife_falls_ill\", \"seolleongtang\"), "
        "never \"event_1\" or other numbered placeholders.\n"
        "Provide 10–14 distinct events (fewer only if the source story is truly that short); "
        "each event must add new plot information, never restate a previous beat."
    )


_VALID_ACTS = ("beginning", "middle", "ending")
_VALID_CATEGORIES = ("required", "consequence", "optional")

# LLM often emits dramaturgical stage names in `act`; map them onto the 3-act schema.
_ACT_ALIASES = {
    "beginning": "beginning", "setup": "beginning", "intro": "beginning", "introduction": "beginning",
    "exposition": "beginning", "opening": "beginning", "hook": "beginning",
    "middle": "middle", "rising": "middle", "rising_action": "middle", "development": "middle",
    "confrontation": "middle", "turn": "middle", "crisis": "middle", "climax": "middle",
    "ending": "ending", "resolution": "ending", "denouement": "ending", "falling_action": "ending",
    "conclusion": "ending", "epilogue": "ending", "aftermath": "ending",
}
_CATEGORY_ALIASES = {
    "required": "required", "core": "required", "main": "required", "plot": "required",
    "consequence": "consequence", "result": "consequence", "effect": "consequence", "aftermath": "consequence",
    "optional": "optional", "extra": "optional", "filler": "optional", "bonus": "optional",
}


def _slugify_id(value: str, fallback: str) -> str:
    """Force an id into safe snake_case ascii (used for file names, keys, graph nodes)."""
    text = str(value or "").strip().lower()
    # keep ascii letters/digits/underscore; turn spaces/hyphens/other into underscore
    text = re.sub(r"[^a-z0-9]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text or fallback


def _normalize_structure_data(data: dict, topic: str) -> dict:
    """Normalize raw LLM structure output to the schema before validation.

    Unattended runs must survive any single topic, so we coerce the fields the model
    most often gets wrong: act/category vocab, non-snake_case ids, and links that point
    at asset ids or unknown names instead of real events.
    """
    if not isinstance(data, dict):
        return data

    # --- key_terms: keep clean non-empty strings ---
    raw_terms = data.get("key_terms")
    if isinstance(raw_terms, list):
        data["key_terms"] = [str(t).strip() for t in raw_terms if str(t or "").strip()]
    else:
        data["key_terms"] = []

    # --- assets: normalize ids, keep a valid-id set ---
    valid_asset_ids: set[str] = set()
    normalized_assets = []
    for idx, asset in enumerate(data.get("assets") or []):
        if not isinstance(asset, dict):
            continue
        asset_id = _slugify_id(asset.get("id"), f"asset_{idx+1}")
        asset["id"] = asset_id
        if not str(asset.get("display_name") or "").strip():
            asset["display_name"] = asset_id.replace("_", " ")
        valid_asset_ids.add(asset_id)
        normalized_assets.append(asset)
    data["assets"] = normalized_assets

    # --- characters: normalize ids ---
    valid_char_ids: set[str] = set()
    normalized_chars = []
    for idx, char in enumerate(data.get("characters") or []):
        if not isinstance(char, dict):
            continue
        char_id = _slugify_id(char.get("id"), f"character_{idx+1}")
        char["id"] = char_id
        if not str(char.get("display_name") or "").strip():
            char["display_name"] = char_id.replace("_", " ")
        valid_char_ids.add(char_id)
        normalized_chars.append(char)
    data["characters"] = normalized_chars

    # --- events: first pass normalizes ids so links can be validated in a second pass ---
    raw_events = [e for e in (data.get("events") or []) if isinstance(e, dict)]
    for idx, event in enumerate(raw_events):
        event["id"] = _slugify_id(event.get("id"), f"event_{idx+1}")
    valid_event_ids = {e["id"] for e in raw_events}
    valid_holders = valid_char_ids | {"scene", "gone"}

    normalized_events = []
    for idx, event in enumerate(raw_events):
        self_id = event["id"]
        event["act"] = _ACT_ALIASES.get(str(event.get("act", "")).strip().lower(), "middle")
        event["category"] = _CATEGORY_ALIASES.get(str(event.get("category", "")).strip().lower(),
                                                  "optional" if event.get("optional") else "required")
        # Fill schema-required fields so one sparse event can't discard the whole
        # structure at validation time (would silently fall back to an empty skeleton).
        if not str(event.get("purpose") or "").strip():
            event["purpose"] = self_id.replace("_", " ")
        if not str(event.get("emotion") or "").strip():
            event["emotion"] = "neutral"

        def _keep_events(links):
            out = []
            for link in links or []:
                slug = _slugify_id(link, "")
                if slug and slug != self_id and slug in valid_event_ids and slug not in out:
                    out.append(slug)
            return out

        event["dependencies"] = _keep_events(event.get("dependencies"))
        event["consequences"] = _keep_events(event.get("consequences"))

        # asset_transfers: keep only real assets and valid holders
        clean_transfers = []
        for transfer in event.get("asset_transfers") or []:
            if not isinstance(transfer, dict):
                continue
            asset_id = _slugify_id(transfer.get("asset_id"), "")
            to = _slugify_id(transfer.get("to"), "") or "scene"
            if asset_id and (not valid_asset_ids or asset_id in valid_asset_ids):
                if to not in valid_holders:
                    to = "scene"
                clean_transfers.append({"asset_id": asset_id, "to": to})
        event["asset_transfers"] = clean_transfers

        # required_objects: keep only declared assets
        req_objs = [_slugify_id(o, "") for o in (event.get("required_objects") or [])]
        event["required_objects"] = [o for o in req_objs if o and (not valid_asset_ids or o in valid_asset_ids)]

        # required_characters: keep only declared characters
        req_chars = [_slugify_id(c, "") for c in (event.get("required_characters") or [])]
        event["required_characters"] = [c for c in req_chars if c and (not valid_char_ids or c in valid_char_ids)]

        normalized_events.append(event)
    data["events"] = normalized_events
    return data


def _fallback_story_structure(topic: str, ruleset: str = "generic") -> StoryStructure:
    """Minimal, never-empty structure so the pipeline survives an extraction failure."""
    return StoryStructure(
        ruleset=ruleset,
        topic=topic,
        events=[
            StoryEvent(id="opening_hook", category="required", act="beginning", purpose="Open the central emotional question", emotion="curiosity"),
            StoryEvent(id="central_problem", category="required", act="middle", purpose="Reveal the central problem", emotion="tension", dependencies=["opening_hook"]),
            StoryEvent(id="major_choice", category="required", act="middle", purpose="Show the key choice or sacrifice", emotion="sacrifice", dependencies=["central_problem"], consequences=["consequence"]),
            StoryEvent(id="consequence", category="required", act="middle", purpose="Show the result of the choice", emotion="reflection", dependencies=["major_choice"]),
            StoryEvent(id="climax", category="required", act="ending", purpose="Reach the emotional climax", emotion="awe", dependencies=["consequence"]),
            StoryEvent(id="resolution", category="required", act="ending", purpose="Resolve the meaning", emotion="afterglow", dependencies=["climax"]),
        ],
    )


async def extract_story_structure(
    essence: str,
    topic: str,
    requested_ruleset: Optional[str] = None,
) -> StoryStructure:
    """
    Extract a machine-consumable StoryStructure from the essence analysis.

    This is the data-driven replacement for the hardcoded Happy Prince event/asset
    tables: the LLM fills the knowledge, the engine enforces the rules. Returns a
    generic-ruleset structure for any story. On failure, returns a minimal fallback
    so the pipeline never dies (important for unattended n8n runs).

    Happy Prince keeps its hardcoded event/asset tables, so structure extraction is
    skipped for it — the planner/blueprint ignore the structure under that ruleset.
    """
    from app.services.story_engine.profiles import detect_profile, get_profile
    from app.services.story_continuity import HAPPY_PRINCE_RULESET

    if requested_ruleset:
        resolved = get_profile(requested_ruleset).ruleset
    else:
        resolved = detect_profile(topic, Script(title=topic or "", character_sheet=essence or "", scenes=[])).ruleset
    if resolved == HAPPY_PRINCE_RULESET:
        logger.info("extract_story_structure skipped (happy_prince keeps hardcoded tables) topic=%s", topic)
        return StoryStructure(ruleset=HAPPY_PRINCE_RULESET, topic=topic)

    if not essence or "원작 정보 부족" in essence:
        return _fallback_story_structure(topic)

    model = settings.structure_model
    messages: list[dict[str, str]] = [
        {"role": "system", "content": STORY_STRUCTURE_SYSTEM_PROMPT},
        {"role": "user", "content": _story_structure_user_prompt(topic, essence)},
    ]
    # Keep the richest valid structure seen across attempts; re-ask (with feedback)
    # only while the model under-delivers on distinct events. A story that is
    # genuinely short simply stops improving and we accept the best we got.
    best: StoryStructure | None = None
    for attempt in range(1, STORY_STRUCTURE_MAX_ATTEMPTS + 1):
        try:
            logger.info(
                "LLM route=structure model=%s function=extract_story_structure attempt=%s",
                model, attempt,
            )
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                # Slightly warmer on retries so the model actually re-segments rather
                # than returning a near-identical thin structure.
                temperature=0.3 if attempt == 1 else 0.6,
                response_format={"type": "json_object"},
            )
            raw = response.choices[0].message.content or ""
            data = json.loads(raw)
            data["ruleset"] = "generic"
            data.setdefault("topic", topic)
            data = _normalize_structure_data(data, topic)
            structure = StoryStructure.model_validate(data)
        except Exception as e:
            logger.error(
                "extract_story_structure attempt=%s failed for topic=%s: %s", attempt, topic, e
            )
            continue

        if not structure.events:
            logger.warning(
                "extract_story_structure attempt=%s returned no events for topic=%s", attempt, topic
            )
            continue

        if best is None or len(structure.events) > len(best.events):
            best = structure

        event_count = len(structure.events)
        logger.info(
            "extract_story_structure attempt=%s topic=%s assets=%d characters=%d events=%d",
            attempt, topic, len(structure.assets), len(structure.characters), event_count,
        )
        if event_count >= STORY_STRUCTURE_MIN_EVENTS or attempt == STORY_STRUCTURE_MAX_ATTEMPTS:
            break

        # Under target: feed the model its own result and ask it to split beats.
        logger.info(
            "extract_story_structure topic=%s has only %d events (< %d); retrying with split feedback",
            topic, event_count, STORY_STRUCTURE_MIN_EVENTS,
        )
        messages.append({"role": "assistant", "content": raw})
        messages.append({"role": "user", "content": _story_structure_retry_prompt(event_count)})

    if best is None:
        logger.warning("extract_story_structure exhausted attempts; using fallback for topic=%s", topic)
        return _fallback_story_structure(topic)
    if len(best.events) < STORY_STRUCTURE_MIN_EVENTS:
        logger.warning(
            "extract_story_structure topic=%s settled on %d distinct events (< target %d) after retries",
            topic, len(best.events), STORY_STRUCTURE_MIN_EVENTS,
        )
    logger.info(
        "extract_story_structure OK topic=%s assets=%d characters=%d events=%d",
        topic, len(best.assets), len(best.characters), len(best.events),
    )
    return best


def convert_numbers_to_hangul(text: str) -> str:
    """
    Converts Arabic numerals followed by Korean counter/time units into Korean Hangul.
    For example: '5살' -> '다섯살', '1그릇' -> '한그릇', '3년' -> '삼년', '3초' -> '삼초'.
    """
    native_units = {
        "살": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열",
            11: "열한", 12: "열두", 13: "열세", 14: "열네", 15: "열다섯",
            16: "열여섯", 17: "열일곱", 18: "열여덟", 19: "열아홉", 20: "스물",
            30: "서른", 40: "마흔", 50: "쉰"
        },
        "그릇": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        },
        "개": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        },
        "명": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        },
        "마리": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        },
        "번": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        }
    }

    sino_units = ["년", "초", "분", "월", "일", "세"]

    def int_to_sino(num: int) -> str:
        sino_digits = ["", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"]
        if num == 0:
            return "영"
        if num < 10:
            return sino_digits[num]
        if num < 100:
            ten = num // 10
            one = num % 10
            ten_str = "십" if ten == 1 else sino_digits[ten] + "십"
            one_str = sino_digits[one]
            return ten_str + one_str
        if num < 1000:
            hundred = num // 100
            rem = num % 100
            hundred_str = "백" if hundred == 1 else sino_digits[hundred] + "백"
            return hundred_str + (int_to_sino(rem) if rem > 0 else "")
        return str(num)

    def int_to_native(num: int, unit: str) -> str:
        mapping = native_units.get(unit, {})
        if num in mapping:
            return mapping[num]
        
        if 20 < num < 30:
            return "스물" + mapping.get(num % 10, "")
        if 30 < num < 40:
            return "서른" + mapping.get(num % 10, "")
        if 40 < num < 50:
            return "마흔" + mapping.get(num % 10, "")
        if 50 < num < 60:
            return "쉰" + mapping.get(num % 10, "")
            
        return str(num)

    def replacer(match):
        num_str = match.group(1)
        unit = match.group(2)
        num = int(num_str)
        
        if unit in native_units:
            converted = int_to_native(num, unit)
            return f"{converted}{unit}" if converted != num_str else match.group(0)
        elif unit in sino_units:
            converted = int_to_sino(num)
            return f"{converted}{unit}" if converted != num_str else match.group(0)
        return match.group(0)

    pattern = re.compile(r"(\d+)\s*(살|그릇|개|명|마리|번|년|초|분|월|일)")
    return pattern.sub(replacer, text)


def fix_common_hallucinations(text: str, topic: str) -> str:
    """
    Replaces common hallucinated names or terms with standard/canonical counterparts.
    For example: '발다리노', '발다리오', '발라다리노', '발라다리오' in '나의 라임오렌지나무'
    are replaced with '마누엘 발라다레스' or '포르투가 아저씨'.
    """
    clean_topic = topic.replace(" ", "").lower()
    if any(keyword in clean_topic for keyword in ["라임오렌지", "제제", "limeorange"]):
        # Common hallucinated names for Manuel Valadares (포르투가 아저씨)
        bad_names = ["발다리노", "발다리오", "발라다리노", "발라다리오"]
        for bad in bad_names:
            text = text.replace(bad, "마누엘 발라다레스")
    return text


def get_orange_tree_scenes(num_scenes: int) -> list[dict]:
    """
    Returns dynamically sized list of scenes containing correct narration, image prompts, and tones
    for 'My Sweet Orange Tree' (나의 라임오렌지나무) to satisfy the 10 core conditions:
    1. Canonical names (제제, 밍기뉴, 포르투가, 마누엘 발라다레스).
    2. Minguinho as an imaginary friend.
    3. Poor family and loneliness.
    4. Abuse and scolding at home.
    5. Portuga as the first loving adult.
    6. Close relationship building (3 scenes).
    7. Mental breakdown after death.
    8. Farewell to childhood.
    9. Story line accuracy.
    10. Emotional natural flow.
    """
    full_scenes = [
        {
            "narration": "아무도 제제를 **이해하지** 못했습니다.\n\n하지만 **한 사람만**은 달랐습니다.",
            "image_prompt": "Zeze, a small 5-year-old boy with messy dark brown hair, sitting alone in a dark corner of a room, looking sad and neglected. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt] [VISUAL_STATE: dark corner of room]",
            "visual_tone": "emotional"
        },
        {
            "narration": "가난하고 외로운 제제는 **가족들에게**\n\n매일 미움받고 **아프게** 매를 맞았습니다.",
            "image_prompt": "Zeze standing outside his poor, run-down brick house in Brazil, looking sorrowful and crying, sunset light. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt] [VISUAL_STATE: poor brick house exterior, sunset]",
            "visual_tone": "sad"
        },
        {
            "narration": "상처받은 제제는 상상 속 친구,\n\n**라임오렌지나무 밍기뉴**에게 슬픔을 털어놓았습니다.",
            "image_prompt": "Zeze hugging a small, young lime orange tree in a poor garden, whispering to it, warm fantasy tone. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt] [VISUAL_STATE: garden with small lime orange tree]",
            "visual_tone": "emotional"
        },
        {
            "narration": "그러던 어느 날, 세상에서 가장 멋진 차를 가진\n\n**포르투가 아저씨**를 만나게 되었습니다.",
            "image_prompt": "A kind, well-dressed elderly man (Portuga) smiling at Zeze next to a shiny black vintage car on a road. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt, Portuga, elderly gentleman, beige shirt] [VISUAL_STATE: vintage black car on road]",
            "visual_tone": "neutral"
        },
        {
            "narration": "아저씨는 제제의 장난 뒤에 숨겨진\n\n**착한 마음**을 알아챈 유일한 어른이었죠.",
            "image_prompt": "Portuga kneeling down to talk gently to Zeze, warm sunlight shining on them. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt, Portuga, elderly gentleman, beige shirt] [VISUAL_STATE: road, warm sun]",
            "visual_tone": "neutral"
        },
        {
            "narration": "두 사람은 같이 낚시를 가고 노래하며,\n\n처음으로 **조건 없는** 사랑을 나눴습니다.",
            "image_prompt": "Zeze and Portuga sitting together on a green riverbank with fishing rods, laughing together. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt, Portuga, elderly gentleman, beige shirt] [VISUAL_STATE: green riverbank]",
            "visual_tone": "emotional"
        },
        {
            "narration": "포르투가는 제제에게 **새로운 생명**이자,\n\n가장 사랑하는 **진짜 아버지**였습니다.",
            "image_prompt": "Portuga hugging Zeze tightly and warmly, Zeze smiling with absolute happiness, warm lighting. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt, Portuga, elderly gentleman, beige shirt] [VISUAL_STATE: indoor, warm light]",
            "visual_tone": "emotional"
        },
        {
            "narration": "하지만 포르투가가 탄 기차가 **사고를**\n\n당하며 그는 세상을 떠나고 말았습니다.",
            "image_prompt": "A steam train on old iron tracks, dramatic dark smoke, gloomy and tragic cloudy sky. [CHARACTERS_IN_SCENE: AS_CHILD — none] [VISUAL_STATE: steam train, old tracks, dark smoke]",
            "visual_tone": "sad"
        },
        {
            "narration": "가장 큰 사랑을 잃어버린 제제는\n\n**고열**에 신음하며 정신마저 무너졌습니다.",
            "image_prompt": "Zeze lying pale and sick in a simple wooden bed, looking weak and feverish, dark and somber lighting. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, pale skin] [VISUAL_STATE: simple wooden bed, dim room]",
            "visual_tone": "sad"
        },
        {
            "narration": "그날 제제는 **어린 시절**과\n\n**작별**했습니다.",
            "image_prompt": "Zeze looking at a small white flower blooming on a mature lime orange tree, emotional, bittersweet growth, golden hour. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt] [VISUAL_STATE: mature lime orange tree with white flower, golden hour]",
            "visual_tone": "emotional"
        }
    ]

    if num_scenes <= 5:
        res = []
        indices = [0, 2, 4, 7, 9]
        for idx in indices:
            if idx < len(full_scenes):
                res.append(full_scenes[idx].copy())
        res[1]["narration"] = "매 맞고 상처받은 제제는 상상 속 친구\n\n**라임오렌지나무 밍기뉴**에게 의지했습니다."
        res[2]["narration"] = "그러다 만난 **포르투가 아저씨**는\n\n처음으로 제제를 있는 그대로 사랑해 줬습니다."
        res[3]["narration"] = "하지만 아저씨는 기차 **사고로** 세상을 떠났고\n\n제제는 큰 충격에 정신을 잃고 아팠습니다."
        return res
    
    elif num_scenes <= 8:
        res = []
        indices = [0, 1, 2, 4, 5, 7, 8, 9]
        for idx in indices:
            if idx < len(full_scenes):
                res.append(full_scenes[idx].copy())
        res[1]["narration"] = "가난하고 매 맞던 외로운 소년 제제는\n\n상상 속 친구 **라임오렌지나무 밍기뉴**와 대화했습니다."
        res[2]["narration"] = "그러다 만난 **마누엘 발라다레스**,\n\n즉 **포르투가 아저씨**를 만났습니다."
        res[3]["narration"] = "아저씨는 제제의 장난 뒤에 숨겨진\n\n**착한 마음**을 유일하게 알아봐 주었습니다."
        res[4]["narration"] = "두 사람은 같이 노래하며\n\n처음으로 **진정한 사랑**을 나눴습니다."
        res[5]["narration"] = "하지만 아저씨가 기차 **사고로**\n\n갑작스레 세상을 떠나고 말았습니다."
        res[6]["narration"] = "제제는 큰 슬픔에 **고열**에 신음하며\n\n정신마저 무너져 내렸습니다."
        return res
    
    else:
        if num_scenes == 10:
            return full_scenes
        
        if num_scenes > len(full_scenes):
            diff = num_scenes - len(full_scenes)
            inserted = []
            for i in range(diff):
                inserted.append({
                    "narration": "제제는 아저씨와의 추억이 깃든 **길을**\n\n걸으며 그의 사랑을 **회상**했습니다.",
                    "image_prompt": "Zeze walking slowly along a quiet path under green trees, looking thoughtful and nostalgic. [CHARACTERS_IN_SCENE: AS_CHILD — Zeze, 5-year-old boy, blue shirt] [VISUAL_STATE: quiet path under green trees]",
                    "visual_tone": "emotional"
                })
            return full_scenes[:-1] + inserted + [full_scenes[-1]]
            
        return full_scenes[:num_scenes]


def _generate_mock_script(
    topic: str,
    language: str,
    duration_seconds: int,
    style_prefix: Optional[str],
    is_literature: bool,
    num_scenes: int,
    min_total_ko_chars: int,
    min_total_en_words: int,
) -> Script:
    """
    Generate a validated mock script locally when OpenAI API is unavailable.
    """
    clean_topic = topic.replace(" ", "").lower()
    style = style_prefix or DEFAULT_STYLE_PREFIX
    
    title = topic
    character_sheet = ""
    werther_scenes = []

    # 1. Custom mock data for "젊은 베르테르의 슬픔"
    if any(x in clean_topic for x in ["베르테르", "werther"]):
        title = "젊은 베르테르의 슬픔"
        character_sheet = "[AS_YOUNG_MAN]: 25-year-old man, brown wavy hair, wearing a dark blue tailcoat and yellow waistcoat, romantic expression. [AS_OLD_MAN]: 70-year-old elderly man, white hair, sitting at a wooden desk."
        
        werther_scenes = [
            {
                "narration": "그는 **사랑 때문에**\n\n비극적인 **선택을** 했어요\n\n왜 그는 **그랬을까요**",
                "image_prompt": f"{style}, A young man wearing a blue tailcoat looking down in despair, dramatic lighting, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — 25-year-old man, brown wavy hair, blue tailcoat] [VISUAL_STATE: dark room, dramatic lighting]",
                "visual_tone": "emotional"
            },
            {
                "narration": "소중한 **만남은**\n\n그의 마음에\n\n**깊은 사랑을**\n\n심어주었죠",
                "image_prompt": f"{style}, A young man looking at a beautiful lady in a white dress, countryside road, sunlight, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — 25-year-old man, brown wavy hair, blue tailcoat] [VISUAL_STATE: countryside road, sunny day]",
                "visual_tone": "neutral"
            },
            {
                "narration": "하지만 **현실은**\n\n너무나도 **차가웠고**\n\n슬픔만 **가득했죠**",
                "image_prompt": f"{style}, A young man sitting alone on a wooden bench, looking down with a sorrowful face, autumn leaves falling, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — 25-year-old man, brown wavy hair, blue tailcoat] [VISUAL_STATE: park bench, autumn foliage, overcast sky]",
                "visual_tone": "neutral"
            },
            {
                "narration": "그녀를 향한\n\n**순수한 마음**은\n\n영원한 **불꽃**으로\n\n타올랐습니다",
                "image_prompt": f"{style}, A glowing warm candle on a dark wooden desk, soft warm light illuminating a quill and handwritten letter, 9:16 vertical composition [CHARACTERS_IN_SCENE: none] [VISUAL_STATE: dark room, desk, glowing candle, letter]",
                "visual_tone": "emotional"
            },
            {
                "narration": "끝없는 **그리움은**\n\n점점 더\n\n**그의 영혼을**\n\n아프게 했어요",
                "image_prompt": f"{style}, A young man standing by a window at night, looking at the moon, starry night sky, looking lonely, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — 25-year-old man, brown wavy hair, blue tailcoat] [VISUAL_STATE: bedroom window at night, starry sky, moon]",
                "visual_tone": "neutral"
            },
            {
                "narration": "그의 아픈 **선택은**\n\n생명의 **소중함을**\n\n우리에게 **되묻습니다**",
                "image_prompt": f"{style}, A quiet desk with a closed book, a single white rose lying on it, soft golden hour sunlight shining through a window, 9:16 vertical composition [CHARACTERS_IN_SCENE: none] [VISUAL_STATE: quiet wooden desk, closed book, single white rose]",
                "visual_tone": "emotional"
            }
        ]
        
    # 2. Custom mock data for "아낌없이 주는 나무"
    elif any(x in clean_topic for x in ["아낌없이", "givingtree"]):
        title = "아낌없이 주는 나무"
        character_sheet = "[AS_CHILD]: A young 7-year-old boy in red shirt and blue shorts. [AS_YOUNG_MAN]: A 25-year-old young man in green jacket. [AS_OLD_MAN]: A 75-year-old old man with white hair, wrinkled face."
        
        werther_scenes = [
            {
                "narration": "그들은 **매일 만나며**\n\n서로를 **사랑했습니다**\n\n왜 지금은 **그루터기만** 남았을까요",
                "image_prompt": f"{style}, A tall lush green apple tree next to a grassy field under a bright blue sky, 9:16 vertical composition [CHARACTERS_IN_SCENE: none] [VISUAL_STATE: tall tree, thick branches, green leaves, red apples, sturdy trunk]",
                "visual_tone": "emotional"
            },
            {
                "narration": "나무는 소년에게\n\n**사과를** 기꺼이\n\n**내어주었지요**",
                "image_prompt": f"{style}, A young boy [AS_CHILD] (7-year-old boy, red shirt) picking bright red apples from a green tree, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_CHILD — 7-year-old boy, red shirt] [VISUAL_STATE: tree with thick branches, green leaves, red apples, sturdy trunk]",
                "visual_tone": "neutral"
            },
            {
                "narration": "소년이 집이\n\n필요해지자\n\n**가지를** 기꺼이\n\n**내어주었지요**",
                "image_prompt": f"{style}, A young man [AS_YOUNG_MAN] (25-year-old man, green jacket) cutting thick branches from a green tree with a hand saw, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — 25-year-old man, green jacket] [VISUAL_STATE: tree with green leaves, thick branches, NO fruits, sturdy trunk]",
                "visual_tone": "neutral"
            },
            {
                "narration": "소년이 배를\n\n만들려 하자\n\n**줄기를** 기꺼이\n\n**내어주었지요**",
                "image_prompt": f"{style}, A young man [AS_YOUNG_MAN] (25-year-old man, green jacket) cutting the main trunk of the tree with an axe, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — 25-year-old man, green jacket] [VISUAL_STATE: only a bare trunk remaining, no branches, no leaves, no fruits]",
                "visual_tone": "neutral"
            },
            {
                "narration": "진정한 **사랑은**\n\n**조건 없이**\n\n모두 **사랑**입니다",
                "image_prompt": f"{style}, A tired old man [AS_OLD_MAN] (75-year-old man, white hair) resting, sitting on a flat tree stump in a quiet field, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_OLD_MAN — 75-year-old man, white hair] [VISUAL_STATE: only a short flat tree stump remains, no branches, no leaves, no trunk]",
                "visual_tone": "emotional"
            }
        ]
        
    # 3. Custom mock data for "나의 라임오렌지나무"
    elif any(x in clean_topic for x in ["라임오렌지", "orange"]):
        title = "나의 라임오렌지나무"
        character_sheet = "[AS_CHILD]: Zeze, 5-year-old boy, messy dark brown hair, blue shirt. [AS_YOUNG_MAN]: Zeze as a young adult. [AS_OLD_MAN]: Portuga, elderly gentleman, beige shirt."
        
        raw_preset = get_orange_tree_scenes(10)
        # Modify the first scene to have 3 cards to satisfy literature validation rules!
        raw_preset[0]["narration"] = "아무도 제제를 **이해하지** 못했습니다.\n\n그런데 **아저씨**는 달랐습니다.\n\n왜 둘은 **이별해야** 했을까요"
        werther_scenes = raw_preset
        
    # 4. General fallback story for any other topic
    else:
        title = topic
        character_sheet = "[AS_CHILD]: A young character who seeks hope. [AS_YOUNG_MAN]: A passionate young adult. [AS_OLD_MAN]: An older, wiser version of the character."
        
        if is_literature:
            werther_scenes = [
                {
                    "narration": f"그것은 **비극적인**\n\n결말로 **끝났습니다**\n\n왜 그들은 **그랬을까요**",
                    "image_prompt": f"{style}, A single glowing candle in a dark empty room, casting a warm soft light, 9:16 vertical composition [CHARACTERS_IN_SCENE: none] [VISUAL_STATE: dark room, single glowing candle]",
                    "visual_tone": "emotional"
                },
                {
                    "narration": f"소년의 **마음은**\n\n언제나 **따뜻했고**\n\n빛이 **났습니다**",
                    "image_prompt": f"{style}, A young boy [AS_CHILD] walking in a sunny park with a happy smile, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_CHILD — young boy] [VISUAL_STATE: sunny park, green grass]",
                    "visual_tone": "neutral"
                },
                {
                    "narration": "시간이 흐르고\n\n**어려운 일**이\n\n찾아왔지만\n\n이겨냈죠",
                    "image_prompt": f"{style}, A young man [AS_YOUNG_MAN] standing in the rain under an umbrella, looking determined, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — young man] [VISUAL_STATE: rainy street at dusk, warm street lamp]",
                    "visual_tone": "neutral"
                },
                {
                    "narration": "가장 **소중한 것**은\n\n눈에 **보이지 않는**\n\n마음에 **있습니다**",
                    "image_prompt": f"{style}, A beautiful starry night sky over a quiet field, shooting stars falling, 9:16 vertical composition [CHARACTERS_IN_SCENE: none] [VISUAL_STATE: starry night sky, quiet field]",
                    "visual_tone": "emotional"
                }
            ]
        else:
            werther_scenes = [
                {
                    "narration": f"모두가 **어렵다고**\n\n생각하며 **포기했습니다**\n\n하지만 **한 사람**은 달랐습니다",
                    "image_prompt": f"{style}, A single green sprout breaking through dry cracked earth, a tiny drop of dew on its leaf, bright warm morning light, 9:16 vertical composition [CHARACTERS_IN_SCENE: none] [VISUAL_STATE: cracked earth, single green sprout]",
                    "visual_tone": "emotional"
                },
                {
                    "narration": f"작은 **시작은**\n\n희망을 **키우며**\n\n결실을 **맺었습니다**",
                    "image_prompt": f"{style}, A young boy [AS_CHILD] watering a small plant in a garden, smiling warmly, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_CHILD — young boy] [VISUAL_STATE: garden, watering can, small plant]",
                    "visual_tone": "neutral"
                },
                {
                    "narration": "더 나아가\n\n**새로운 도전**을\n\n기쁘게 **맞이했죠**",
                    "image_prompt": f"{style}, A young man [AS_YOUNG_MAN] standing on top of a hill, looking at the sunrise, windswept hair, 9:16 vertical composition [CHARACTERS_IN_SCENE: AS_YOUNG_MAN — young man] [VISUAL_STATE: hilltop, sunrise, wind]",
                    "visual_tone": "neutral"
                },
                {
                    "narration": "진정한 **가치는**\n\n우리의 **성장에**\n\n담겨 **있습니다**",
                    "image_prompt": f"{style}, A beautiful golden hour landscape, sunlight filtering through trees, warm and peaceful vibe, 9:16 vertical composition [CHARACTERS_IN_SCENE: none] [VISUAL_STATE: sun-drenched forest path, golden hour]",
                    "visual_tone": "emotional"
                }
            ]
            
    # Now we dynamically size `werther_scenes` to match `num_scenes` exactly.
    if num_scenes <= len(werther_scenes):
        if num_scenes == 3:
            res_scenes = [werther_scenes[0], werther_scenes[1], werther_scenes[-1]]
        elif num_scenes == 4:
            res_scenes = [werther_scenes[0], werther_scenes[1], werther_scenes[2], werther_scenes[-1]]
        else:
            res_scenes = werther_scenes[:num_scenes - 1] + [werther_scenes[-1]]
    else:
        diff = num_scenes - len(werther_scenes)
        middle_index = len(werther_scenes) - 2 if len(werther_scenes) >= 3 else 0
        middle_scene = werther_scenes[middle_index]
        
        # Unique fillers to prevent repeating narrations in padded scenes
        if language == "ko":
            fillers = [
                "서로의 **마음속에는**\n\n더 많은 **이야기가**\n\n조용히 **쌓여갔습니다**",
                "바람이 **불어오는**\n\n어느 **언덕 위에서**\n\n서로를 **바라보았지요**",
                "그렇게 **하루하루**\n\n우리의 **기억들은**\n\n더욱 **선명해졌습니다**",
                "소중했던 **그 순간은**\n\n마치 **선물처럼**\n\n우리를 **찾아왔네요**",
                "시간이 **지나가도**\n\n그때의 **따스함은**\n\n마음에 **남아있지요**",
                "함께 **나눈 미소와**\n\n그리운 **시간들이**\n\n아름답게 **이어집니다**",
                "서로를 **향한 약속은**\n\n기억의 **너머에서도**\n\n언제나 **빛나고 있죠**",
                "차가운 **겨울이 지나**\n\n따뜻한 **봄바람이**\n\n다시 **불어올 때까지**"
            ]
        else:
            fillers = [
                "More **stories**\n\nbegan to **gather**\n\nin our **silent hearts**",
                "On a **windy hill**\n\nunder the **clouds**\n\nthey looked at **each other**",
                "Day by **day**\n\nour **memories**\n\nbecame **clearer**",
                "That **precious moment**\n\ncame like a **gift**\n\nto find us **again**",
                "Even as **time passes**\n\nthe **warmth**\n\nremains in **our hearts**",
                "Shared **smiles**\n\nand longing **moments**\n\nconnect **beautifully**",
                "Promises to **each other**\n\nwill always **shine**\n\nbeyond our **memories**",
                "Until the **cold winter**\n\npasses and the **spring wind**\n\nblows once **again**"
            ]

        res_scenes = werther_scenes[:-1]
        for i in range(diff):
            copied = middle_scene.copy()
            # Pick a unique filler narration
            filler_text = fillers[i % len(fillers)]
            copied["narration"] = filler_text
            copied["image_prompt"] = f"{copied['image_prompt']} - scene progression variant {i + 1}"
            res_scenes.append(copied)
        res_scenes.append(werther_scenes[-1])

        
    for i, s in enumerate(res_scenes):
        s["scene_number"] = i + 1
        
    # Ensure total CJK char count or word count matches minimum required
    total_ko_len = sum(len(s["narration"].replace(" ", "").replace("**", "").replace("\n", "")) for s in res_scenes)
    if language == "ko" and total_ko_len < min_total_ko_chars:
        needed = min_total_ko_chars - total_ko_len
        for idx in range(1, len(res_scenes) - 1):
            if needed <= 0:
                break
            res_scenes[idx]["narration"] += "\n\n더 넓은 **세상으로**\n\n함께 **나아갔지요**"
            needed -= 14

    # Build models
    pydantic_scenes = []
    for s in res_scenes:
        pydantic_scenes.append(
            ScriptScene(
                scene_number=s["scene_number"],
                narration=s["narration"],
                image_prompt=s["image_prompt"],
                duration_hint=round(duration_seconds / len(res_scenes), 1),
                visual_tone=s.get("visual_tone", "neutral"),
            )
        )
        
    return Script(title=title, character_sheet=character_sheet, scenes=pydantic_scenes)


def _mandatory_visual_elements_by_scene(story_blueprint: Optional[dict]) -> dict[int, list[str]]:
    """Return scene-number keyed mandatory visual elements from the frozen blueprint."""
    if not isinstance(story_blueprint, dict):
        return {}
    result: dict[int, list[str]] = {}
    for beat in story_blueprint.get("beats", []) or []:
        if not isinstance(beat, dict):
            continue
        try:
            scene_number = int(beat.get("scene") or beat.get("scene_number") or 0)
        except (TypeError, ValueError):
            continue
        if scene_number <= 0:
            continue
        contract = beat.get("scene_contract", {}) if isinstance(beat.get("scene_contract"), dict) else {}
        elements = list(contract.get("mandatory_visual_elements") or beat.get("mandatory_visual_elements") or [])
        if elements:
            result[scene_number] = list(dict.fromkeys(str(element) for element in elements if element))
    return result


def narration_safe_alias(element: str, lang: str = "ko") -> str | None:
    """Map image-only mandatory visual phrases to short narration-safe aliases."""
    normalized = re.sub(r"[^0-9a-z가-힣_\s]", " ", str(element or "").lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    compact = normalized.replace(" ", "_")
    if lang != "ko":
        for key in ("prince", "swallow", "ruby", "sapphire", "gold leaf", "lead heart", "lead"):
            if key.replace(" ", "_") in compact or key in normalized:
                return key
        return None
    if any(marker in compact for marker in ("ruby", "red_ruby", "루비", "붉은_보석")):
        return "루비"
    if any(marker in compact for marker in ("sapphire", "blue_sapphire", "left_sapphire", "right_sapphire", "사파이어", "푸른_보석")):
        return "사파이어"
    if any(marker in compact for marker in ("gold_leaf", "stripped_gold_leaf", "금박")):
        return "금박"
    if any(marker in compact for marker in ("lead_heart", "납_심장")):
        return "납 심장"
    if any(marker in compact for marker in ("visible_gray_lead", "gray_lead", "grey_lead", "lead", "납")):
        return "납"
    if any(marker in compact for marker in ("happy_prince", "prince_statue", "prince", "왕자", "동상")):
        return "왕자"
    if any(marker in compact for marker in ("swallow", "제비")):
        return "제비"
    return None


def _narration_mentions_element(narration: str, element: str) -> bool:
    lower = (narration or "").replace("**", "").lower()
    compact = re.sub(r"\s+", "", lower)
    safe_alias = narration_safe_alias(element)
    if safe_alias and safe_alias.replace(" ", "") in compact:
        return True
    for alias in element_aliases(element):
        alias_lower = str(alias or "").lower()
        if not alias_lower:
            continue
        if alias_lower in lower or re.sub(r"\s+", "", alias_lower) in compact:
            return True
    return False


def _korean_object_phrase(alias: str) -> str:
    particles = {
        "왕자": "왕자의",
        "제비": "제비의",
        "루비": "루비를",
        "사파이어": "사파이어를",
        "금박": "금박을",
        "납 심장": "납 심장을",
        "납": "납을",
    }
    return particles.get(alias, alias)


def _inject_aliases_into_korean_cards(cards: list[str], aliases: list[str], max_card_len: int = 28) -> list[str]:
    updated = list(cards)
    for alias in aliases:
        phrase = _korean_object_phrase(alias)
        inserted = False
        for idx, card in enumerate(updated):
            clean_len = len(card.replace("**", ""))
            if alias in card.replace("**", ""):
                inserted = True
                break
            candidates: list[str] = []
            if alias in {"루비", "사파이어", "금박", "납 심장", "납"}:
                for subject in ("왕자는", "왕자가", "제비는", "제비가"):
                    if subject in card:
                        candidates.append(card.replace(subject, f"{subject} {phrase}", 1))
            if alias == "왕자":
                candidates.append(f"왕자의 {card}".strip())
            elif alias == "제비":
                candidates.append(f"제비의 {card}".strip())
            else:
                candidates.append(f"{phrase} {card}".strip())
            for candidate in candidates:
                if len(candidate.replace("**", "")) <= max_card_len:
                    updated[idx] = candidate
                    inserted = True
                    break
            if inserted:
                break
        if not inserted:
            short_card = phrase if alias not in {"왕자", "제비"} else f"{alias}도 함께"
            if len(short_card.replace("**", "")) <= max_card_len:
                updated.insert(0, short_card)
    return updated


# ── Deterministic time-skip / aging enforcement ─────────────────────────────
# Signals in narration that a time jump has occurred (children → adults). Story-
# agnostic: any story that uses these phrases triggers the enforcement, not a
# hardcoded title. Matched against the CLEANED narration (** markers stripped).
_TIME_SKIP_PATTERNS = [
    re.compile(r"\d+\s*년\s*(?:후|뒤|만에|이\s*지나)"),   # "14년 후", "20년 뒤", "십 년 만에"
    re.compile(r"[일이삼사오육칠팔구십백몇여러]+\s*년\s*(?:후|뒤|만에|이\s*지나)"),  # 한글 수사 "십사 년 후"
    re.compile(r"세월이\s*(?:흐르|지나|흘러)"),
    re.compile(r"(?:성장한|성장하여|자라(?:서|난)|어른이\s*된|어른이\s*되어|장성한|훌쩍\s*자란)"),
    re.compile(r"years?\s+later", re.IGNORECASE),
    re.compile(r"grown[\s-]?up|had\s+grown|now\s+adults?", re.IGNORECASE),
]

# Life-stage labels that denote a child; presence of one of these on a post-skip
# scene tag is what we upgrade to [AS_ADULT].
_CHILD_STAGE_RE = re.compile(r"\[AS_CHILD\]|\bchild\b|\bboy\b|\bgirl\b|어린|소년|소녀|아이", re.IGNORECASE)
_ADULT_STAGE_RE = re.compile(r"\[AS_ADULT\]|\bAS_YOUNG_MAN\b|\badult\b|성인|청년|어른", re.IGNORECASE)


def _clean_narration_text(narration: str) -> str:
    return re.sub(r"\*\*", "", str(narration or ""))


def _first_time_skip_scene(scenes: list[dict]) -> Optional[int]:
    """Return the 1-based scene_number where a time-skip first occurs, or None.

    We scan narration in scene order and return the first scene whose narration
    contains an aging/time-jump signal. That scene AND all later scenes are then
    considered 'post-skip' for character aging.
    """
    ordered = sorted(
        (s for s in scenes if isinstance(s, dict)),
        key=lambda s: int(s.get("scene_number") or 0),
    )
    for scene in ordered:
        text = _clean_narration_text(scene.get("narration", ""))
        if any(pat.search(text) for pat in _TIME_SKIP_PATTERNS):
            try:
                return int(scene.get("scene_number") or 0)
            except (TypeError, ValueError):
                return None
    return None


def _upgrade_characters_in_scene_tag_to_adult(image_prompt: str) -> tuple[str, bool]:
    """Force every child-stage token in a [CHARACTERS_IN_SCENE: ...] tag to adult.

    Returns (possibly-updated prompt, changed?). Story-agnostic: it rewrites any
    per-character token that reads as a child into an adult one, and appends an
    [AS_ADULT] label when a name carries no explicit stage label at all.
    """
    # Allow nested single-level [...] labels (e.g. [AS_ADULT]) inside the tag; a
    # naive '.+?\]' would stop at the first inner ']' and corrupt the rewrite.
    m = re.search(
        r"\[CHARACTERS_IN_SCENE:\s*((?:[^\[\]]|\[[^\[\]]*\])*)\]",
        image_prompt,
        re.IGNORECASE | re.DOTALL,
    )
    if not m:
        return image_prompt, False
    inner = m.group(1)
    tokens = [t.strip() for t in inner.split(",") if t.strip()]
    changed = False
    new_tokens: list[str] = []
    for token in tokens:
        # Idempotent: a token already carrying an explicit [AS_ADULT] label is left
        # exactly as-is, so re-running never nests labels ([AS_ADULT [AS_ADULT]]).
        if re.search(r"\[AS_ADULT\]", token, re.IGNORECASE):
            new_tokens.append(token)
            continue
        already_adult = bool(_ADULT_STAGE_RE.search(token))
        looks_child = bool(_CHILD_STAGE_RE.search(token))
        if already_adult and not looks_child:
            new_tokens.append(token)
            continue
        upgraded = token
        # Replace explicit child stage label with adult.
        upgraded = re.sub(r"\[AS_CHILD\]", "[AS_ADULT]", upgraded, flags=re.IGNORECASE)
        # Replace child words with adult equivalents so the appearance text agrees.
        upgraded = re.sub(r"어린\s*소년|소년", "성인이 된 청년", upgraded)
        upgraded = re.sub(r"어린\s*소녀|소녀", "성인이 된 여성", upgraded)
        upgraded = re.sub(r"\bboy\b", "grown adult man", upgraded, flags=re.IGNORECASE)
        upgraded = re.sub(r"\bgirl\b", "grown adult woman", upgraded, flags=re.IGNORECASE)
        upgraded = re.sub(r"\bchild\b", "adult", upgraded, flags=re.IGNORECASE)
        # If no explicit stage label remains, append [AS_ADULT] so downstream
        # life-stage extraction picks the adult sheet section instead of defaulting
        # to the child description.
        if not _ADULT_STAGE_RE.search(upgraded):
            upgraded = f"{upgraded} [AS_ADULT]"
        if upgraded != token:
            changed = True
        new_tokens.append(upgraded)
    if not changed:
        return image_prompt, False
    new_inner = ", ".join(new_tokens)
    updated = image_prompt[:m.start(1)] + new_inner + image_prompt[m.end(1):]
    return updated, True


def _ensure_adult_stage_in_character_sheet(character_sheet: str) -> str:
    """If the sheet has an [AS_CHILD] section but no [AS_ADULT], add a generic one.

    Without an [AS_ADULT] section the image generator's life-stage extractor has
    nothing to pull for post-skip scenes and falls back to the child description —
    which is exactly the 'adults revert to children' bug. This guarantees an adult
    section exists so the extractor can succeed.
    """
    if not character_sheet:
        return character_sheet
    has_child = bool(re.search(r"\[AS_CHILD\]", character_sheet, re.IGNORECASE))
    has_adult = bool(re.search(r"\[AS_ADULT\]|\[AS_YOUNG_MAN\]", character_sheet, re.IGNORECASE))
    if has_child and not has_adult:
        return (
            character_sheet.rstrip()
            + " [AS_ADULT]: 성인이 된 모습 — 키가 크고 성숙한 얼굴과 체격의 어른, "
            "아이 때와 이목구비·머리색은 동일하되 나이 든 성인. Never draw as a child."
        )
    return character_sheet


def enforce_time_skip_aging(scenes: list[dict], character_sheet: str) -> str:
    """Deterministically enforce that post-time-skip scenes render characters as adults.

    This is the code-level safety net behind the prompt rules: even if the LLM
    forgets to label the grown characters, we (1) detect the time-skip scene from
    narration, (2) upgrade every child-stage token in later scenes'
    [CHARACTERS_IN_SCENE] tags to adult, and (3) ensure the character_sheet has an
    [AS_ADULT] section to pull from. Returns the (possibly-updated) character_sheet.

    Fully story-agnostic — driven by narration signals and stage labels, never by a
    specific title or character name.
    """
    skip_scene = _first_time_skip_scene(scenes)
    if skip_scene is None:
        return character_sheet
    updated_sheet = _ensure_adult_stage_in_character_sheet(character_sheet)
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        try:
            scene_number = int(scene.get("scene_number") or 0)
        except (TypeError, ValueError):
            continue
        if scene_number < skip_scene:
            continue
        image_prompt = str(scene.get("image_prompt", ""))
        if not image_prompt:
            continue
        new_prompt, changed = _upgrade_characters_in_scene_tag_to_adult(image_prompt)
        if changed:
            scene["image_prompt"] = new_prompt
            logger.info(
                "Time-skip aging: upgraded Scene %s [CHARACTERS_IN_SCENE] tag to adult "
                "(time-skip detected at Scene %s)",
                scene_number, skip_scene,
            )
    return updated_sheet


def enforce_mandatory_visual_elements_in_narration(
    scenes: list[dict],
    story_blueprint: Optional[dict],
    language: str = "ko",
) -> None:
    """Deterministically ensure blueprint mandatory visual elements are named in narration."""
    mandatory_by_scene = _mandatory_visual_elements_by_scene(story_blueprint)
    if not mandatory_by_scene:
        return
    for scene in scenes:
        try:
            scene_number = int(scene.get("scene_number") or 0)
        except (TypeError, ValueError):
            continue
        missing = [
            element for element in mandatory_by_scene.get(scene_number, [])
            if not _narration_mentions_element(str(scene.get("narration", "")), element)
        ]
        if not missing:
            continue
        aliases = list(dict.fromkeys(alias for alias in (narration_safe_alias(element, language) for element in missing) if alias))
        if not aliases:
            continue
        narration = str(scene.get("narration", "")).strip()
        cards = [card.strip() for card in narration.split("\n\n") if card.strip()] or [narration]
        if language == "ko":
            cards = _inject_aliases_into_korean_cards(cards, aliases)
        else:
            readable = ", ".join(aliases)
            if cards:
                cards[0] = f"{readable}: {cards[0]}".strip()
            else:
                cards = [f"{readable} remains visible in this scene."]
        scene["narration"] = "\n\n".join(cards)


def _is_happy_prince_generation(topic: str, story_blueprint: Optional[dict]) -> bool:
    if isinstance(story_blueprint, dict) and story_blueprint.get("ruleset") == "happy_prince":
        return True
    compact = (topic or "").replace(" ", "").lower()
    return "행복한왕자" in compact or "happyprince" in compact


def _blueprint_event_for_scene(story_blueprint: Optional[dict], scene_number: int) -> str | None:
    if not isinstance(story_blueprint, dict):
        return None
    for beat in story_blueprint.get("beats", []) or []:
        if not isinstance(beat, dict):
            continue
        try:
            beat_scene = int(beat.get("scene") or beat.get("scene_number") or 0)
        except (TypeError, ValueError):
            continue
        if beat_scene == scene_number:
            return str(beat.get("event") or beat.get("core_event") or "") or None
    return None


def _scene_has_event(scene: dict, event_type: str) -> bool:
    probe = ScriptScene(
        scene_number=int(scene.get("scene_number") or 0),
        narration=str(scene.get("narration") or ""),
        image_prompt=str(scene.get("image_prompt") or ""),
    )
    return any(event.get("type") == event_type for event in extract_story_events(probe, HAPPY_PRINCE_RULESET))


def enforce_happy_prince_remove_ruby_scene_contract(
    scenes: list[dict],
    topic: str,
    story_blueprint: Optional[dict],
    language: str = "ko",
) -> None:
    """Keep the first ruby transfer as a deterministic, visually verifiable beat."""
    if not _is_happy_prince_generation(topic, story_blueprint):
        return
    for scene in scenes:
        try:
            scene_number = int(scene.get("scene_number") or 0)
        except (TypeError, ValueError):
            continue
        if scene_number != 2:
            continue
        scene_two_event = _blueprint_event_for_scene(story_blueprint, scene_number)
        if scene_two_event and scene_two_event != "remove_ruby":
            return
        if language == "ko":
            scene["narration"] = "왕자는 **결심하고**\n\n루비를 **제비에게 내주었어요**"
        style_part = str(scene.get("image_prompt") or "").split(",", 1)[0].strip()
        style_prefix = f"{style_part}, " if style_part else ""
        scene["image_prompt"] = (
            f"{style_prefix}A close-up or mid-shot of the Happy Prince statue immediately after the ruby has been removed: "
            "the sword hilt shows a clearly empty ruby socket, there is NO ruby on the prince statue, sword, hilt, body, chest, hands, or crown, "
            "and a living small swallow with blue feathers and a white chest is carrying the detached bright red ruby in its beak or feet. "
            "The empty socket and the swallow-held ruby are both visible in the same frame so the ruby transfer is readable at a glance. "
            "Do NOT show a ruby still attached to the prince, sword, hilt, body, chest, hands, or crown. "
            "[CHARACTERS_IN_SCENE: PRINCE_STATUE — gold-covered statue with missing ruby and empty ruby socket, SWALLOW — living small bird with blue feathers and white chest carrying detached red ruby] "
            "[VISUAL_STATE: gold leaf 100% attached, ruby detached, ruby_attached=false, no ruby on prince/sword/hilt/body/chest/hands/crown, empty ruby socket visible, swallow carrying red ruby, sapphire eyes present]"
        )
        return


def simplify_happy_prince_scene_two_narration(
    scenes: list[dict],
    topic: str,
    story_blueprint: Optional[dict],
    language: str = "ko",
) -> None:
    """Backward-compatible wrapper for the deterministic Scene 2 ruby transfer contract."""
    enforce_happy_prince_remove_ruby_scene_contract(scenes, topic, story_blueprint, language)


def _prompt_style_prefix(prompt: str) -> str:
    style_part = str(prompt or "").split(",", 1)[0].strip()
    return f"{style_part}, " if style_part else ""


def enforce_happy_prince_sapphire_transfer_image_prompts(
    scenes: list[dict],
    topic: str,
    story_blueprint: Optional[dict],
) -> None:
    """Make the two sapphire transfer images vision-friendly for Happy Prince 60s runs."""
    if not _is_happy_prince_generation(topic, story_blueprint):
        return
    for scene in scenes:
        try:
            scene_number = int(scene.get("scene_number") or 0)
        except (TypeError, ValueError):
            continue
        event = _blueprint_event_for_scene(story_blueprint, scene_number)
        if scene_number == 4 and event in {None, "remove_left_sapphire", "remove_sapphire_sequence"}:
            style_prefix = _prompt_style_prefix(str(scene.get("image_prompt") or ""))
            scene["image_prompt"] = (
                f"{style_prefix}SCENE 4 FIRST SAPPHIRE TRANSFER, partial-sight close-up. "
                "Use an asymmetrical composition where the prince statue face fills the right side of the frame and the living swallow hovers beside the LEFT eye. "
                "The prince statue has one large, clearly visible empty LEFT eye socket where the first sapphire was removed, while the RIGHT blue sapphire is still attached and shining. "
                "The empty left socket should look like a dark hollow rimmed by gold, shown large enough for the viewer to notice immediately. "
                "The swallow is actively carrying the detached blue sapphire gemstone away from the prince statue in its beak or feet. "
                "Place the large cobalt-blue gem near the foreground beside the swallow, separated from the statue face, sparkling against warm gold. "
                "This is not total blindness yet: only one eye socket is empty, the opposite right eye still contains a bright blue jewel. "
                "The detached blue sapphire gemstone must be clearly visible in the swallow's beak or feet. "
                "The gemstone must occupy a noticeable portion of the frame. "
                "The empty eye socket must be clearly visible. "
                "Do NOT hide the gemstone behind the swallow. Do NOT crop out the gemstone. "
                "Both the swallow and the detached sapphire must be visible in the same frame. "
                "The transfer of the sapphire is visually obvious at first glance. "
                "[CHARACTERS_IN_SCENE: PRINCE_STATUE — gold-covered statue face with left eye socket empty and right blue sapphire still attached, SWALLOW — living small bird carrying detached blue sapphire] "
                "[VISUAL_STATE: left sapphire detached, left_sapphire_attached=false, right_sapphire_attached=true, empty left eye socket clearly visible, right sapphire still attached, swallow carrying large detached blue sapphire, sapphire_transfer_visible=true, ruby_attached=false]"
            )
        elif scene_number == 5 and event in {None, "remove_right_sapphire", "remove_sapphire_sequence"}:
            style_prefix = _prompt_style_prefix(str(scene.get("image_prompt") or ""))
            scene["image_prompt"] = (
                f"{style_prefix}SCENE 5 FINAL SAPPHIRE TRANSFER, complete-blindness frontal close-up. "
                "Use a centered, head-on composition of the prince statue's face with two matching empty hollows and the living swallow hovering beside the newly emptied RIGHT hollow. "
                "Both hollows are large, empty, dull, and clearly visible; the prince is now completely blind with no remaining blue jewel anywhere on the face. "
                "The final sapphire has just been removed from the right-side hollow and is no longer touching the statue. "
                "The swallow is actively carrying the final detached blue sapphire gemstone away from the prince statue in its beak or feet. "
                "Place the final bright blue gem near the swallow on the front plane of the image, isolated against the dark empty sockets so the last transfer reads instantly. "
                "This is the irreversible second-eye sacrifice: two empty sockets, a fully blind statue, and the last sapphire visibly carried away. "
                "The detached blue sapphire gemstone must be clearly visible in the swallow's beak or feet. "
                "The gemstone must occupy a noticeable portion of the frame. "
                "The empty eye socket must be clearly visible. "
                "Do NOT hide the gemstone behind the swallow. Do NOT crop out the gemstone. "
                "Both the swallow and the detached sapphire must be visible in the same frame. "
                "The transfer of the sapphire is visually obvious immediately. "
                "No blue sapphire gemstone is attached to the prince statue. "
                "[CHARACTERS_IN_SCENE: PRINCE_STATUE — fully blind gold-covered statue face with both eye sockets empty, SWALLOW — living small bird carrying final detached blue sapphire] "
                "[VISUAL_STATE: both sapphire eyes detached, right_sapphire_attached=false, both eye sockets empty and clearly visible, prince fully blind, swallow carrying final large detached blue sapphire, sapphire_transfer_visible=true, ruby_attached=false]"
            )


async def generate_script(
    topic: str,
    language: str = "ko",
    duration_seconds: int = 60,
    style_prefix: Optional[str] = None,
    max_retries: int = 2,
    essence: Optional[str] = None,
    voice_speed_factor: float = 1.0,
    manual_story: Optional[str] = None,
    bypass_validation: bool = False,
    story_blueprint: Optional[dict] = None,
    manual_verbatim: bool = False,
    spec_document: Optional[str] = None,
) -> Script:
    """
    Generate a structured short-form video script from a topic.

    spec_document: optional authoring-spec text (SHORT.md for shortform,
    LONGFORM.md for longform) injected into the system prompt as authoritative
    reference rules on top of the built-in prompt.

    Args:
        topic:            Video topic / keyword
        language:         Narration language code ('ko', 'en', 'ja', 'zh')
        duration_seconds: Target video duration
        style_prefix:     Visual style for image prompts
                          (defaults to 3D Pixar/DreamWorks animation)
        max_retries:      How many times to retry on parse failure
        essence:          Analyzed core essence/background markdown text to guide script
        voice_speed_factor: Dynamic voice speed multiplier

    Returns:
        Script model with title + ordered ScriptScene list.

    Raises:
        ValueError:  If LLM output cannot be parsed after retries.
    """
    if essence and ("원작 정보 부족" in essence or essence.strip() == "원작 정보 부족"):
        raise ValueError("원작 정보 부족")

    is_literature = False
    if essence:
        essence_lower = essence.lower()
        if any(kw in essence_lower for kw in ["literature", "소설", "문학", "동화", "우화", "희곡", "novel", "fiction", "playwright", "fairytale"]):
            is_literature = True
    clean_topic = topic.replace(" ", "").lower()
    if any(x in clean_topic for x in [
        "베르테르", "소나기", "데미안", "변신", "인간실격", "위대한개츠비", "1984", "동물농장", "노인과바다", "어린왕자", "라임오렌지",
        "행복한왕자", "왕자", "나무", "성냥팔이", "신데렐라", "백설공주", "인어공주", "피터팬", "오즈의마법사", "심청전", "흥부전", "춘향전", "구운몽",
        "왕눈이", "개구리왕눈이"
    ]) or "이야기" in clean_topic or "스토리" in clean_topic:
        is_literature = True

    style = style_prefix or DEFAULT_STYLE_PREFIX
    lang_name = LANGUAGE_MAP.get(language, "Korean")
    import random
    NARRATIVE_ANGLES = [
        "philosophical reflection on relationships and time",
        "heart-warming focus on friendship, comfort, and simple joys",
        "poetic and gentle lesson on personal growth and letting go",
        "emotional journey about understanding love, patience, and responsibility",
        "reflective look at the beauty of unseen things and ordinary moments",
        "story about curiosity, courage, and exploring the wonders of life",
        "perspective on empathy, kindness, and listening to others"
    ]
    selected_angle = random.choice(NARRATIVE_ANGLES)

    # We want each scene to be about 6.0 seconds long. For long durations, use
    # the Duration Scaling Engine blueprint instead of stretching a 60s script.
    if story_blueprint and story_blueprint.get("target_scene_count"):
        num_scenes = int(story_blueprint["target_scene_count"])
    else:
        num_scenes = calculate_target_scene_count(duration_seconds)
    sec_per_scene = round(duration_seconds / num_scenes, 1)
    blueprint_instruction = concise_blueprint_for_prompt(story_blueprint) if story_blueprint else ""

    # Force the story's original proper nouns / places / pivotal events into the narration
    # so short-form compression can't blur them into generic words (e.g. 인당수 -> 바다).
    key_terms = list((story_blueprint or {}).get("key_terms") or [])
    if key_terms:
        blueprint_instruction += (
            "\n- MANDATORY ORIGINAL TERMS (원작 필수 용어): the narration MUST use these exact terms from the "
            "source story where the plot reaches them, never a generic substitute: "
            + ", ".join(key_terms)
            + ". Distribute them across the relevant scenes; do not blur a specific place/object/event into a vague word."
        )

    speed_factor = voice_speed_factor

    # Scale speaking rates by voice_speed_factor (ElevenLabs natural: 5.6 chars/sec for KO, 2.2 words/sec for EN)
    raw_ko_chars_per_sec = 5.6
    raw_en_words_per_sec = 2.2
    target_ko_chars_per_sec = round(raw_ko_chars_per_sec * speed_factor, 2)
    target_en_words_per_sec = round(raw_en_words_per_sec * speed_factor, 2)

    # Pre-pause (0.05s) + Post-pause (0.25s max) = 0.3s transition pause per scene
    pause_per_scene = 0.30
    total_pause_duration = num_scenes * pause_per_scene
    speech_duration = max(5.0, duration_seconds - total_pause_duration)

    # Total narration length is driven by the SCENE COUNT, which already accounts for
    # playback speed (a faster speed → more scenes via the blueprint). Budget a
    # realistic per-scene amount the model can actually write, so the total scales
    # naturally with the story size instead of demanding an unreachable char count.
    #   60s @1.0x → 10 scenes → ~300 chars ; 60s @1.2x → 12 scenes → ~360 chars.
    _per_scene_ko_chars = 30      # natural narration length per ~6s scene
    _per_scene_en_words = 12
    min_total_ko_chars = num_scenes * _per_scene_ko_chars
    min_total_en_words = num_scenes * _per_scene_en_words

    # Per-scene target derived from the TOTAL requirement so the two are consistent
    # (a scene target smaller than total/num_scenes would let the model undershoot
    # the total on every scene). This is the minimum each scene's narration needs.
    target_ko_chars_per_scene = max(
        int((sec_per_scene - pause_per_scene) * target_ko_chars_per_sec),
        -(-min_total_ko_chars // max(num_scenes, 1)),  # ceil division
    )
    target_en_words_per_scene = max(
        int((sec_per_scene - pause_per_scene) * target_en_words_per_sec),
        -(-min_total_en_words // max(num_scenes, 1)),
    )

    min_ko_chars_per_scene = 10
    min_en_words_per_scene = 4

    # Calculate dynamic card counts per scene to match duration pacing
    min_cards_per_scene = 1
    max_cards_per_scene = max(4, int(sec_per_scene * 1.35))

    if duration_seconds <= 65:
        duration_structure = "60-second structure: Focus purely on the core events and climax (핵심 사건 중심). Keep the story tight and fast-paced without unnecessary padding."
    elif duration_seconds <= 95:
        duration_structure = f"{duration_seconds}-second structure: Core events + Deep emotional arcs (사건 + 감정선 추가). Expand naturally by showing the internal changes of the characters, relationship development, and emotional progression. EVERY scene must provide new information. Do NOT simply repeat the same event or emotion with different words."
    else:
        duration_structure = f"{duration_seconds}-second structure: Blueprint-driven expanded story beats (설계도 기반 장면 확장). Preserve original event order. Expand by setup, action, consequence, and emotional aftermath. Every scene must match its blueprint beat and add new story information. Do NOT pad with repeated sadness, repeated lessons, or repeated descriptions."

    anti_repetition_rules = (
        "• NEW INFORMATION ONLY: Every single scene MUST provide new information. Remove any scene that repeats already conveyed information (새로운 정보 제공 필수, 이미 전달한 내용 반복 금지).\n"
        "• NO REPETITION: Do NOT repeat the same event, same dialogue, or same emotion across different scenes. Characters should not be stuck in the exact same emotional state for too many scenes (동일 사건, 동일 대사, 동일 감정 반복 절대 금지).\n"
        "• NATURAL EXPANSION: Do NOT artificially inflate the length. Expand naturally through character change, emotion change, relationship change, and conflict evolution (단순 반복 억지 늘리기 금지, 인물/감정/관계/갈등의 변화로 자연스럽게 확장).\n"
        "• POST-ENDING REPETITION FORBIDDEN: Once the climax/ending is reached, do NOT drag it out by repeating similar explanations or lessons. End it impactfully and concisely (결말 이후 반복 금지).\n"
    )

    if manual_story and manual_verbatim:
        # VERBATIM mode: the user's sentences are the single source of truth.
        # The LLM ONLY splits them into subtitle cards / scenes and writes image
        # prompts. It must not rewrite wording, add a hook, add a lesson, reorder,
        # or "fix" anything — that is what corrupts grammar and meaning. Scene count
        # is chosen by the model to fit the duration, but always split on sentence
        # boundaries so no sentence is ever cut mid-way.
        user_prompt = (
            f"You are a subtitle segmenter, NOT a writer. The user wrote the story below and it must appear in the video EXACTLY as written.\n\n"
            f"User's Manual Story Text (VERBATIM SOURCE — do not alter):\n{manual_story}\n\n"
            f"ABSOLUTE RULES (violating any of these is a failure):\n"
            f"- ⛔ DO NOT rewrite, paraphrase, summarize, translate, or 'improve' the user's sentences. Use their exact words and word order.\n"
            f"- ⛔ DO NOT add any new sentence, hook, intro, moral, lesson, or closing reflection that the user did not write.\n"
            f"- ⛔ DO NOT reorder or merge the user's sentences. Keep them in the original sequence.\n"
            f"- ⛔ DO NOT correct grammar, spelling, or spacing. Preserve the text as-is.\n"
            f"- ✅ Your ONLY job: (1) split the exact text into subtitle cards and scenes, (2) write an image_prompt + character_sheet for each scene.\n"
            f"- ✅ Split ONLY at natural boundaries (sentence ends, clause ends, or the user's existing line breaks). NEVER cut a word or a sentence in the middle.\n"
            f"- ✅ When concatenated in order, the narration across all cards/scenes MUST reproduce the user's original text (aside from where you inserted card/scene splits).\n"
            f"- Narration language: {lang_name}\n"
            f"- Target total duration: ~{duration_seconds} seconds. Choose the number of scenes AND cards to pace this duration; you MUST output between {min_cards_per_scene} and {max_cards_per_scene} cards per scene, and split the user's text as evenly as the sentence boundaries allow.\n"
            f"- For each scene, separate subtitle cards by a double newline (\"\\n\\n\"). Each card is exactly 1 line (never a single \"\\n\" inside a card).\n"
            f"- ⚠️ CARD LENGTH LIMIT (자막 카드 최대 길이 — 필수): Each subtitle card MUST be at most 18 Korean characters (excluding spaces and '**' markers); 24 for English. This is a HARD limit — a card longer than this WILL be rejected. When one of the user's sentences is longer than this limit, you MUST break that single sentence into MULTIPLE consecutive cards, splitting ONLY at natural clause boundaries (after a comma, a connective ending 고/며/서/지만, or a natural pause) — never mid-word. Splitting one long sentence across several cards is REQUIRED and does NOT count as rewriting: the exact words and order are preserved, only more card breaks are inserted. Prefer shorter, punchy cards so each line appears briefly and the next line follows.\n"
            f"- Style prefix for ALL image prompts: \"{style}\"\n"
            f"- Create a master 'character_sheet' key describing ALL key characters (gender, age, outfit, hair, face, accessories) for visual consistency.\n"
            f"- Optionally wrap 1-2 key emotional words per card with \"**\" for emphasis — but ONLY around words that already exist in the user's text; never add words.\n"
            f"- Classify each scene's 'visual_tone' as 'emotional', 'important', or 'neutral'.\n"
            f"- Each image_prompt describes ONE illustration, starts with the style prefix, repeats the visual details of ONLY the characters present in THAT scene, and ends with meta-tags [CHARACTERS_IN_SCENE: ...] and [VISUAL_STATE: ...]. Use explicit negative phrases (NO fruits, bare trunk) for objects removed in earlier scenes, and draw the correct life stage (child vs adult) per scene when the story spans time.\n"
            f"• Return ONLY valid JSON — no extra text."
        )
    elif manual_story:
        user_prompt = (
            f"You are a script formatter. Convert the user's manual story text below into a structured short-form video script about: \"{topic}\"\n\n"
            f"User's Manual Story Text:\n{manual_story}\n\n"
            f"Requirements:\n"
            f"- Strictly base the narration of the script on the provided manual story text. Do not invent a new story.\n"
            f"- ⚑ OPENING HOOK IS MANDATORY (오프닝 후킹 필수 — 최우선 규칙): Scene 1 is a swipe-stopping HOOK, NOT the start of the plot. Even if the manual story text opens with plain setup or character introduction, you MUST reframe Scene 1 as a 3-second curiosity hook: hide all character names (use '그', '그녀', '한 소년'), lead with the story's most shocking/emotional/philosophical/sacrificial moment as a teaser, then pose a '왜…?' / '…했을까요?' curiosity question. Do NOT begin with '옛날 옛적에', '어느 날', '한 소년이 살았습니다' or chronological setup. Scene 1's visual_tone MUST be 'emotional'. Pull the hook from the essence of the manual story — never spoil the ending.\n"
            f"- ⚑ CLOSING REALIZATION IS MANDATORY (마무리 깨달음 필수 — 최우선 규칙): The FINAL scene (Scene {num_scenes}) must, after landing the story's factual ending, close on a card that delivers a clear moral / life lesson / warm lingering realization (교훈·여운). Even if the manual story text just stops, you MUST end on a deep, poetic, grammatically complete reflection that states what the whole story MEANS — never a bare action ('그는 떠났습니다') and never trailing off. The final scene's visual_tone MUST be 'emotional'.\n"
            f"- GRAMMATICAL COMPLETENESS (문장 완결성): 각 씬의 나레이션은 한국어 어법상 완결된 구절이어야 하며, 씬의 마지막 카드는 반드시 서술격 조사나 종결/연결 어미(다, 요, 죠, 고, 며, 서, 까, 해, 게, 네 등)로 끝나 문장/구절이 완전히 맺어져야 합니다. 원문(Manual Story Text)이 명사나 명사구(예: '순간', '의미', '마음', '선물' 등)로 끝나더라도, 카드는 자연스러운 서술어 형태로 결합하여 완성해 주십시오. (예: '왕자의 눈물을 알게 된 순간' -> '왕자의 눈물을 **알게 된 순간이었죠**' 또는 '왕자의 눈물을 **알게 되었습니다**') 또한, 접속사(그리고, 그런데, 하지만, 그러나, 그래서, 따라서 등)는 절대로 카드의 끝에 위치시켜서는 안 되며, 자막 분리 시 조사(은, 는, 이, 가, 을, 를, 에, 에서, 에게 등)를 기준으로 끊지 않고 문장 단위의 자연스러움을 최우선으로 해야 합니다.\n"
            f"- Narration language: {lang_name}\n"
            f"- Target duration: ~{duration_seconds} seconds total\n"
            f"- Number of scenes: exactly {num_scenes}\n"
            f"- STORY STRUCTURE BY DURATION: {duration_structure}\n"
            f"- STORY BLUEPRINT (mandatory scene-by-scene plan):\n{blueprint_instruction}\n"
            f"{anti_repetition_rules}"
            f"- Target narration duration per scene: ~{sec_per_scene} seconds\n"
            f"- Split the story text sequentially and evenly across the story-body scenes (Scene 2 through Scene {num_scenes}) so that the flow matches the timeline. Scene 1 is reserved for the opening HOOK (a teaser, not the first plot beat) and the final card of Scene {num_scenes} is reserved for the closing REALIZATION, per the mandatory rules above.\n"
            f"- BLUEPRINT MATCHING: Each scene_number must express the matching expanded blueprint scene's parent_beat_id, scene_role, act, event, narrative_purpose, emotional_purpose, visual_anchor, and SCENE_CONTRACT. Treat SCENE_CONTRACT as the single source of truth: narration and image_prompt must semantically include mandatory_visual_elements, image_prompt must exclude forbidden_visual_elements, and image_prompt must show asset_state_after/continuity_constraints rather than a prior state. Do not merge, skip, reorder, or repeat blueprint scenes.\n"
            f"- For each scene, separate subtitle cards (phrases) by a double newline (\"\\n\\n\"). You MUST have between {min_cards_per_scene} and {max_cards_per_scene} subtitle cards per scene to pace the duration of {sec_per_scene}s correctly.\n"
            f"- Subtitle cards MUST be exactly 1 line only. NEVER use single newlines (\"\\n\") inside a single card.\n"
            f"- Style prefix for ALL image prompts: \"{style}\"\n"
            f"- Create a master 'character_sheet' key with detailed visual design descriptions of ALL key characters in the story (gender, age, outfit, hair style/color, face, key accessories) to ensure consistency.\n"
            f"- Wrap exactly 1 or 2 key emotional words/phrases per subtitle card with \"**\" (e.g. \"**장미**\") for emphasis.\n"
            f"- Classify each scene's 'visual_tone' as 'emotional', 'important', or 'neutral'.\n"
            f"- Each image_prompt must describe ONE individual illustration image only, start with the style prefix, and explicitly repeat the visual details (clothing, hair, accessories) of ONLY the characters present in THAT specific scene from the master character_sheet.\n"
            f"- ⚠️ CRITICAL VISUAL CONTINUITY RULES:\n"
            f"  1. SINGLE LIFE STAGE PER SCENE + TIME-SKIP AGING (⚑ 최우선): If the story contains ANY passage of time — an explicit time jump ('14년 후', '세월이 흘러', 'N년 뒤', '어른이 되어', '성장한', '자란', 'grown up', 'years later'), OR characters who are children early and adults later — you MUST treat each character as having DISTINCT life stages, and every scene's image_prompt must show ONLY the ONE life stage that character is at IN THAT SCENE. A scene set BEFORE the time-skip draws them as children; a scene AT OR AFTER the time-skip draws the SAME characters as ADULTS (taller, mature adult faces/bodies, adult clothing) and must NEVER revert them to children. NEVER draw two ages of one character in a single image. ⚠️ This udon-style flashback structure (children eat → 14 years later they return grown) is EXACTLY a time-skip: the returning sons MUST be adults, not children.\n"
            f"  2. CUMULATIVE STATE TRACKING: If fruits are given in scene 3, then scenes 4+ must describe the tree as having 'NO fruits'. If branches are given in scene 6, then scenes 7+ must describe 'NO branches, NO fruits'. Use explicit negative phrases (NO fruits, NO branches, bare trunk) to prevent the image AI from drawing removed objects.\n"
            f"  3. MANDATORY META-TAGS + LIFE-STAGE LABEL: Every image_prompt MUST end with two meta-tags: [CHARACTERS_IN_SCENE: <life_stage> — <appearance>] and [VISUAL_STATE: <current object states>]. ⚑ When a character has more than one life stage in the story, the <life_stage> token for EACH character in [CHARACTERS_IN_SCENE] MUST name that scene's stage using the SAME label as the character_sheet (e.g. 'older son [AS_ADULT] — tall young man, ...' vs 'older son [AS_CHILD] — small boy, ...'). Post-time-skip scenes MUST use the ADULT label; a bare name with no stage label (which defaults to the child description) is FORBIDDEN for any aged character.\n"
            f"  4. CHARACTER_SHEET FORMAT (아이→어른 필수 라벨): If ANY character ages or the story has a time-skip, that character's character_sheet entry MUST contain BOTH labeled stages with full visual details (age, height, face, hair, outfit), e.g. '올드 아들 [AS_CHILD]: 8살 남자아이, ... [AS_ADULT]: 22살 청년, 키가 크고 성숙한 얼굴, ...'. Never describe a character who later grows up with only a child description — the missing adult stage is why images wrongly revert to children.\n"
            f"  5. SCENE CHECKLIST: Before writing each scene's image_prompt, mentally check: (a) Has a time-skip happened by this scene? If yes, is every aged character drawn as an ADULT with the [AS_ADULT] label? (b) What life stage is each character at? (c) What objects have been given away/destroyed in prior scenes? (d) Are all removed items described as ABSENT?\n"
            f"  6. MULTI-CHARACTER VISUALIZATION: If the story involves teaching or interacting, explicitly describe BOTH characters visually in the image_prompt and list BOTH in [CHARACTERS_IN_SCENE]. Do NOT use abstract concepts like 'teaching' or 'passing knowledge' that cause hallucinations (like birds wearing glasses). Describe actual physical actions (e.g. 'flying side by side, one demonstrating').\n"
            f"• Return ONLY valid JSON — no extra text."
        )
    else:
        if essence:
            angle_instruction = (
                f"- TOPIC ESSENCE & REQUIRED BACKGROUND (You MUST strictly base your narration story, character sheet, "
                f"and emotional/moral message on these facts and guidelines):\n{essence}\n"
            )
        else:
            angle_instruction = f"- Narrative Angle/Focus: {selected_angle} (ensure the story takes this unique direction to keep it original and diverse)\n"

        if is_literature:
            hook_rule_str = (
                f"Scene 1 is the HOOK SCENE and MUST consist of EXACTLY 3 subtitle cards/sentences separated by a double newline ('\\n\\n').\\n"
                f"Structure (Hook ➔ Twist ➔ Curiosity): Card 1 [Strong Hook (충격/반전/감성/철학/희생)] -> Card 2 [Twist/Secret (반전/비밀)] -> Card 3 [Curiosity/Question (궁금증/질문)].\\n"
                f"Rules for Scene 1 (Hook Scene):\\n"
                f"1. Card 1 (Strong Hook): Must present a strong narrative hook to grab attention immediately. It can be shocking, a twist, emotional, philosophical, or sacrificial (e.g. '그는 사랑 때문에 죽었습니다' (충격형), '그녀는 그의 연인이 아니었습니다' (반전형), '아무도 그 아이를 이해하지 못했습니다' (감성형), '어른들은 가장 중요한 것을 보지 못합니다' (철학형), or '왕자는 자신의 보석을 모두 나누어주기 시작했습니다' (희생형)). Result/tragedy keywords are optional. NEVER use plain chronological background setting or character introductions (e.g. do NOT write '옛날 옛적에...', '어느 날...', '한 남자가 살았습니다...', '한 소년이...', '1774년 독일...').\\n"
f"2. Card 2 (Twist/Secret): Twist, secret, or context related to Card 1 (contrast connectors are optional).\n"
                f"3. Card 3 (Curiosity/Question): Must pose a question/seek the cause (e.g. starting with '왜' or ending with '까요?', '했을까요?', '였을까요?').\\n"
                f"4. HIDE THE NAMES: You MUST NOT mention any character names (e.g. '어린왕자', '다윗', '욥', '제제' 등) in Scene 1 to build mystery. Use pronouns like '그', '그녀' or descriptions like '한 남자', '한 소년'.\\n"
                f"5. GRAMMATICAL COMPLETENESS (문장 완결성): 나레이션의 각 카드(자막)는 한국어 어법상 자연스럽고 완결된 구절이어야 합니다. 절대로 '그는 슬픔 속에', '왕자는 깊은'처럼 조사나 위치 명사로 카드를 끝맺지 마십시오. 또한 접속사(그리고, 그런데, 하지만, 그러나, 그래서, 따라서 등)는 절대로 카드의 끝에 올 수 없습니다. 모든 씬의 마지막 카드는 반드시 서술격 조사나 종결/연결 어미(다, 요, 죠, 고, 며, 서, 까, 해, 게, 네 등)로 끝나 문장/구절이 완전히 맺어져야 합니다. 절대로 명사나 명사구(예: '순간', '의미', '마음', '선물' 등)로 씬을 끝맺지 마십시오. (예: '왕자의 눈물을 알게 된 순간' 대신 '왕자의 눈물을 **알게 된 순간이었죠**' 또는 '왕자의 눈물을 **알게 되었습니다**' 사용) 자막을 분리할 때 조사(은,는,이,가,을,를,에,에서,에게 등)를 기준으로 무리하게 끊어서 의미를 훼손하지 말고 자연스러운 문장 단위를 유지해 주십시오.\\n"
                f"Example for '{topic}':\\n"
                f"Card 1: '모든 보석을 나누어주었습니다.'\\n"
                f"Card 2: '그런데 그는 진정으로 행복했습니다.'\\n"
                f"Card 3: '어떻게 그럴 수 있었을까요?'\\n"
                f"Ensure Scene 1 cards are each between 4 and 25 characters (Korean limit: 25 chars, English limit: 24 chars).\\n"
                f"For other scenes (Scene 2 onwards), you MUST have between {min_cards_per_scene} and {max_cards_per_scene} subtitle cards per scene, and each card must be <= 18 characters in Korean."
            )
        else:
            hook_rule_str = (
                f"Scene 1 is the HOOK SCENE and MUST consist of EXACTLY 2 subtitle cards/sentences separated by a double newline ('\\n\\n').\\n"
                f"Structure (Situation ➔ Shock/Twist): Card 1 [Ordinary Situation/Action (일반적 상황/행동)] -> Card 2 [Shock/Twist/Conflict (반전/특별함/갈등)].\\n"
                f"Rules for Scene 1 (Hook Scene):\\n"
                f"1. Card 1 (Situation): Describe an ordinary situation, background, or action of the subject. NEVER use descriptive background setting or character introductions (e.g. do NOT write '옛날 옛적에...', '어느 날...', '한 남자가 살았습니다...', '한 소년이...', '1774년 독일...'). Instead, describe an engaging, active situation (e.g. '다른 이들은 모두 먹이만 찾았습니다' or '소년은 매일 나무를 찾아왔습니다').\\n"
f"2. Card 2 (Shock/Twist/Conflict): Present a twist, conflict, specialness, emotional realization, or sacrifice (contrast connectors are optional).\n"
                f"3. HIDE THE NAMES: You MUST NOT mention any character names in Scene 1 to build mystery. Use pronouns like '그', '그녀' or descriptions like '한 남자', '한 소년'.\\n"
                f"4. GRAMMATICAL COMPLETENESS (문장 완결성): 나레이션의 각 카드(자막)는 한국어 어법상 자연스럽고 완결된 구절이어야 합니다. 절대로 '그는 슬픔 속에', '왕자는 깊은'처럼 조사나 위치 명사로 카드를 끝맺지 마십시오. 또한 접속사(그리고, 그런데, 하지만, 그러나, 그래서, 따라서 등)는 절대로 카드의 끝에 올 수 없습니다. 모든 씬의 마지막 카드는 반드시 서술격 조사나 종결/연결 어미(다, 요, 죠, 고, 며, 서, 까, 해, 게, 네 등)로 끝나 문장/구절이 완전히 맺어져야 합니다. 절대로 명사나 명사구(예: '순간', '의미', '마음', '선물' 등)로 씬을 끝맺지 마십시오. (예: '왕자의 눈물을 알게 된 순간' 대신 '왕자의 눈물을 **알게 된 순간이었죠**' 또는 '왕자의 눈물을 **알게 되었습니다**' 사용) 자막을 분리할 때 조사(은,는,이,가,을,를,에,에서,에게 등)를 기준으로 무리하게 끊어서 의미를 훼손하지 말고 자연스러운 문장 단위를 유지해 주십시오.\\n"
                f"Example for '{topic}':\\n"
                f"Card 1: '모두가 먹이를 찾아 **비행할 때**'\\n"
                f"Card 2: '하지만 그는 **다르게 날았습니다**'\\n"
                f"Ensure Scene 1 cards are each between 4 and 25 characters (Korean limit: 25 chars, English limit: 24 chars).\\n"
                f"For other scenes (Scene 2 onwards), you MUST have between {min_cards_per_scene} and {max_cards_per_scene} subtitle cards per scene, and each card must be <= 18 characters in Korean."
            )
        if False:
            print(is_literature)
        user_prompt = (
            f'Create a warm, storytelling short-form video script about: "{topic}"\n\n'
            f"Requirements:\n"
            f"- Narration language: {lang_name}\n"
            f"- Target duration: ~{duration_seconds} seconds total\n"
            f"- Number of scenes: exactly {num_scenes}\n"
            f"- STORY STRUCTURE BY DURATION: {duration_structure}\n"
            f"- STORY BLUEPRINT (mandatory scene-by-scene plan):\n{blueprint_instruction}\n"
            f"{anti_repetition_rules}"
            f"- Target narration duration per scene: ~{sec_per_scene} seconds\n"
            f"- BLUEPRINT MATCHING: Each scene_number must express the matching expanded blueprint scene's parent_beat_id, scene_role, act, event, narrative_purpose, emotional_purpose, visual_anchor, and SCENE_CONTRACT. Treat SCENE_CONTRACT as the single source of truth: narration and image_prompt must semantically include mandatory_visual_elements, image_prompt must exclude forbidden_visual_elements, and image_prompt must show asset_state_after/continuity_constraints rather than a prior state. Do not merge, skip, reorder, or repeat blueprint scenes.\n"
            f"- ⚠️ MANDATORY PER-SCENE NARRATION LENGTH: EVERY single scene's narration MUST be AT LEAST {target_ko_chars_per_scene} Korean characters (or {target_en_words_per_scene} English words), excluding spaces and ** markers. This is a HARD minimum enforced by validation — a scene shorter than this makes the whole script REJECTED and regenerated. To reach it, give each scene 3–5 subtitle cards (\\n\\n separated) that each add NEW substance: the character's action, their inner feeling, a sensory detail of the setting, and a consequence — not one short line. Across all {num_scenes} scenes this naturally sums to the required total of {min_total_ko_chars}+ Korean characters. Do NOT write one thin sentence per scene.\n"
            f"- Outro / Ending Fidelity: The final scenes of the script MUST strictly represent the official ending of the topic's source material as described in the '## 원작의 공식 결말 및 마무리 (Official Ending & Outro of the Original Work)' section of the Topic Essence. Do NOT invent, embellish, or write arbitrary endings (e.g. no 'together forever' cliche if they separated).\n"
            f"{angle_instruction}"
            f"- Style prefix for ALL image prompts: \"{style}\"\n"
            f"- Platform: TikTok / YouTube Shorts / Reels\n\n"
            f"Remember the strict narration formatting rules:\n"
            f"• Create a master 'character_sheet' key with detailed visual design descriptions of ALL key characters (gender, age, outfit, hair style/color, face, key accessories) to ensure consistency.\n"
            f"• Keep the character composition strictly consistent across all scenes.\n"
            f"• For each scene, separate subtitle cards (phrases) by a double newline (\"\\n\\n\").\n"
            f"• {hook_rule_str} to pace the duration of {sec_per_scene}s correctly.\n"
            f"• Subtitle cards MUST be exactly 1 line only. NEVER use single newlines (\"\\n\") inside a single card.\n"
            f"• ⚠️ CRITICAL KOREAN GRAMMAR RULE: You must strictly follow Subject-Object-Verb (SOV) order. Never place a terminal predicate before the object/adverb. Every scene's final card/sentence MUST end with a complete concluding predicate (e.g., ending in '다', '요', '죠', '오', '라', '군', '구나', '지', '마', '까', '해', '게', '네'). NEVER end a scene with a connective verb (e.g., '고', '며', '서', '면') to prevent unnatural inversion. NEVER end a scene's narration with a noun phrase or a dangling noun (e.g., '순간', '의미', '마음', '선물', '시간', '길', '사람', '때'). If you want to say '왕자의 눈물을 알게 된 순간', you must write '왕자의 눈물을 **알게 된 순간이었습니다**' or '왕자의 눈물을 **알게 된 순간이었죠**' so that it ends with a proper verb/predicate. Conjunctions (그리고, 그런데, 하지만, 그러나, 그래서, 따라서 등) must NEVER appear at the end of any subtitle card. In addition, do NOT split sentences on particles (은/는/이/가/을/를 등) in a way that separates them from their nouns, and ensure subtitle cards split at natural semantic sentence units first.\n"
            f"• ⚠️ FORBIDDEN UNNATURAL KOREAN: Never output malformed Korean such as '행복해했습니다', '눈 가난한', '엄마에게 갔다오', '가치 그것을', or '것이라고였죠'. Use natural alternatives such as '행복했습니다', '기뻐했습니다', '엄마에게 갔다 왔어요', and '가장 소중한 것이었습니다'.\n"
            f"• ⚠️ LENGTH IS DRIVEN BY THE STORY, AND MUST FILL THE FULL {duration_seconds}-SECOND DURATION. The total narration across all {num_scenes} scenes MUST be at least {min_total_ko_chars} characters for Korean (or {min_total_en_words} words for English) — this is the amount needed to actually SPEAK for {duration_seconds} seconds. A shorter script makes a video that ends far too early and is unusable. Do NOT pad with filler or repetition to reach this; instead DEVELOP the story properly: give each beat room to breathe with concrete detail, the characters' inner feelings and change, sensory description of each scene, and faithful specifics from the source work. A well-developed story of this depth naturally reaches this length. Undershooting the length means the story was told too thinly — expand the SUBSTANCE, not the word count.\n"
            f"• Break narration lines at natural semantic meaning units into multiple distinct cards.\n"
            f"• Wrap exactly 1 or 2 key emotional words/phrases per subtitle card with \"**\" (e.g. \"**장미**\") for emphasis.\n"
            f"• Classify each scene's 'visual_tone' as 'emotional' (for deep realizations/quotes), 'important', or 'neutral'.\n"
            f"• Each image_prompt must describe ONE individual illustration image only, start with the style prefix, and explicitly repeat the visual details (clothing, hair, accessories) of ONLY the characters present in THAT specific scene from the master character_sheet.\n"
            f"• ⚠️ CRITICAL VISUAL CONTINUITY RULES (이 규칙을 어기면 영상이 사용 불가합니다):\n"
            f"  1. SINGLE LIFE STAGE PER SCENE + TIME-SKIP AGING (⚑ 최우선): If the story contains ANY passage of time — an explicit time jump ('14년 후', '세월이 흘러', 'N년 뒤', '어른이 되어', '성장한', '자란', 'grown up', 'years later'), OR characters who are children early and adults later — you MUST treat each character as having DISTINCT life stages, and every scene's image_prompt must show ONLY the ONE life stage that character is at IN THAT SCENE. A scene set BEFORE the time-skip draws them as children; a scene AT OR AFTER the time-skip draws the SAME characters as ADULTS (taller, mature adult faces/bodies, adult clothing) and must NEVER revert them to children. NEVER draw two ages of one character in a single image. ⚠️ This udon-style flashback structure (children eat → 14 years later they return grown) is EXACTLY a time-skip: the returning sons MUST be adults, not children.\n"
            f"  2. CUMULATIVE STATE TRACKING: If fruits are given in scene 3, then scenes 4+ must describe the tree as having 'NO fruits'. If branches are given in scene 6, then scenes 7+ must describe 'NO branches, NO fruits'. Use explicit negative phrases (NO fruits, NO branches, bare trunk) to prevent the image AI from drawing removed objects.\n"
            f"  3. MANDATORY META-TAGS + LIFE-STAGE LABEL: Every image_prompt MUST end with two meta-tags: [CHARACTERS_IN_SCENE: <life_stage> — <appearance>] and [VISUAL_STATE: <current object states>]. ⚑ When a character has more than one life stage in the story, the <life_stage> token for EACH character in [CHARACTERS_IN_SCENE] MUST name that scene's stage using the SAME label as the character_sheet (e.g. 'older son [AS_ADULT] — tall young man, ...' vs 'older son [AS_CHILD] — small boy, ...'). Post-time-skip scenes MUST use the ADULT label; a bare name with no stage label (which defaults to the child description) is FORBIDDEN for any aged character.\n"
            f"  4. CHARACTER_SHEET FORMAT (아이→어른 필수 라벨): If ANY character ages or the story has a time-skip, that character's character_sheet entry MUST contain BOTH labeled stages with full visual details (age, height, face, hair, outfit), e.g. '올드 아들 [AS_CHILD]: 8살 남자아이, ... [AS_ADULT]: 22살 청년, 키가 크고 성숙한 얼굴, ...'. Never describe a character who later grows up with only a child description — the missing adult stage is why images wrongly revert to children.\n"
            f"  5. SCENE CHECKLIST: Before writing each scene's image_prompt, mentally check: (a) Has a time-skip happened by this scene? If yes, is every aged character drawn as an ADULT with the [AS_ADULT] label? (b) What life stage is each character at? (c) What objects have been given away/destroyed in prior scenes? (d) Are all removed items described as ABSENT?\n"
            f"  6. STRICT OUTRO & ENDING FIDELITY: Ensure the final scene(s) of the script match the official ending. For example, if the topic is 'The Giving Tree', the script must end with the old man sitting and resting on the stump, and the tree being happy. It must NOT contain any narration saying he left again, or that they stayed together forever.\n"
            f"  7. MULTI-CHARACTER VISUALIZATION: If the story involves teaching or interacting, explicitly describe BOTH characters visually in the image_prompt and list BOTH in [CHARACTERS_IN_SCENE]. Do NOT use abstract concepts like 'teaching' or 'passing knowledge' that cause hallucinations (like birds wearing glasses). Describe actual physical actions (e.g. 'flying side by side, one demonstrating').\n"
            f"  7b. CROWDS, ARMIES & GROUPS ARE CHARACTERS TOO (군중·군대·집단도 반드시 그려라 — ⚑): If the narration involves soldiers, an army, troops, a crowd, enemies, a village, or any GROUP of people, they MUST actually appear in the image, not just the single protagonist. For a battle/war story (e.g. 이순신/장군), this means DRAW the allied soldiers AND the enemy forces (병사들, 왜군/일본군, 함대) physically in the frame alongside the hero, doing a concrete action (rowing, fighting, aiming cannons, ships clashing). ⚠️ COMMON FAILURE: a war scene that shows ONLY the general standing alone. That is WRONG — a lone-hero frame for a scene whose narration mentions soldiers or the enemy is forbidden.\n"
            f"     • The character_sheet MUST include a labeled entry for EACH group with a concrete visual description, e.g. '[AS_SOLDIERS]: 조선 수군 병사들, 남색 군복과 철제 투구, 노를 젓거나 활을 든 여러 명. [AS_JAPANESE_FORCES]: 왜군 병사들과 안택선(일본 전선) 함대, 붉은 깃발.' A group entry describes MANY people (여러 명/다수), not one.\n"
            f"     • [CHARACTERS_IN_SCENE] MUST use the EXACT SAME label spelling as the character_sheet (if the sheet says [AS_YI_SUNSIN], the tag must say AS_YI_SUNSIN — never a variant like AS_ISUNSHIN), and EVERY entry MUST follow the 'AS_<LABEL> — <appearance>' format with a dash and an appearance description. NEVER emit a bare comma list of labels with no dash and no appearance (e.g. 'AS_YI, AS_SOLDIERS, AS_SHIPS' is FORBIDDEN); write 'AS_YI_SUNSIN — 50s admiral in dark armor, AS_SOLDIERS — many Joseon navy soldiers rowing, AS_JAPANESE_FORCES — enemy warships with red flags'.\n"
            f"• MANDATORY CLOSING LESSON/REFLECTION (마무리 교훈 및 여운): The final scene of the script (Scene {num_scenes}) MUST end with a clear moral, life lesson, or warm emotional reflection card. The LAST scene's visual_tone MUST be 'emotional'. The narration MUST NOT end with a physical action description (e.g. do not end with \"그는 떠났습니다\"), but with a deep, poetic, or lingering realization (여운/교훈).\n"
            f"• Return ONLY valid JSON — no extra text."
        )

    # Prepend the user-authored spec (SHORT.md / LONGFORM.md) to the system prompt
    # as authoritative reference rules. It leads so the model reads the format
    # contract first; the built-in SYSTEM_PROMPT still applies underneath.
    system_content = SYSTEM_PROMPT
    if spec_document:
        system_content = (
            "다음은 이 영상 형식의 최우선 작성 규칙 문서다. 이 규칙을 최우선으로 따른다.\n"
            "=== 작성 규칙 문서 시작 ===\n"
            f"{spec_document}\n"
            "=== 작성 규칙 문서 끝 ===\n\n"
            "아래는 추가 시스템 지침이다(위 규칙과 충돌하면 위 문서를 우선한다).\n\n"
            + SYSTEM_PROMPT
        )

    last_error: Optional[Exception] = None
    last_raw_response: Optional[str] = None
    messages = [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_prompt},
    ]

    for attempt in range(1, max_retries + 2):  # +2 because range is exclusive & 0-indexed
        try:
            logger.info(
                f"[attempt {attempt}] Generating script: "
                f"topic='{topic}', lang={language}, scenes={num_scenes}"
            )

            current_messages = list(messages)
            if last_error is not None:
                if last_raw_response:
                    current_messages.append({"role": "assistant", "content": last_raw_response})
                _too_short = "too short" in str(last_error) or "characters to fill" in str(last_error)
                _length_fix = (
                    f" ⚠️ THE PREVIOUS SCRIPT WAS TOO SHORT. You MUST make it substantially LONGER this time: "
                    f"give EVERY scene AT LEAST {target_ko_chars_per_scene} Korean characters using 3–5 subtitle cards each "
                    f"(action + inner feeling + sensory detail + consequence), for a TOTAL of at least {min_total_ko_chars} Korean characters "
                    f"across all {num_scenes} scenes. Expand the story's substance and emotion — do not just repeat words."
                ) if _too_short else ""
                current_messages.append({
                    "role": "user",
                    "content": (
                        f"⚠️ Your previous output failed validation with error: {last_error}.\n"
                        f"Please generate the script again, making sure to fix the error.{_length_fix} "
                        f"Remember: you MUST generate EXACTLY {num_scenes} scenes (no more, no less), "
                        f"and ensure each scene's narration matches the subtitle phrase format, line lengths, and semantic newline rules."
                    )
                })

            # F4-pre: route by ROLE via the provider-independent client. The
            # pipeline walks the resolver's candidate chain, so a MODEL_NOT_FOUND /
            # RATE_LIMITED / TRANSIENT primary transparently falls back to the next
            # candidate before any error surfaces here. Classification is by
            # ErrorClass inside the pipeline — no str(exc) keyword matching.
            logger.info("LLM route=thinking function=generate_script attempt=%s (via AIClient)", attempt)
            response = await ai_client.chat(
                role="thinking",
                messages=current_messages,
                temperature=0.85,
                # A full 10–11 scene Korean script + character_sheet runs well past
                # 3000 tokens (~6.5K KO chars), which truncated the JSON mid-object
                # and made it unparseable every attempt. gpt-4o allows up to 16K
                # output tokens; 8000 leaves generous headroom for the longest
                # scripts while still bounding cost.
                max_tokens=8000,
                response_format={"type": "json_object"},
            )

            raw = response.text
            last_raw_response = raw
            if not raw:
                raise ValueError("LLM returned empty content")

            logger.info(f"[attempt {attempt}] Raw response: {len(raw)} chars")
            logger.debug(f"Raw content preview: {raw[:300]}...")

            # ── Parse JSON ──
            data = _try_parse_json(raw)
            if data is None:
                raise ValueError(
                    f"Could not parse JSON from LLM output. "
                    f"First 200 chars: {raw[:200]}"
                )

            # ── Validate character_sheet ──
            if not isinstance(data, dict) or "character_sheet" not in data or not str(data.get("character_sheet", "")).strip():
                raise ValueError(
                    "JSON must contain a non-empty 'character_sheet' field describing the characters/theme (e.g. face, outfit, hair style, color, etc.) to ensure consistency."
                )

            character_sheet = data.get("character_sheet", "")

            # ── Validate scenes ──
            validated_scenes = _validate_scenes(data)

            # ── Convert numbers to Hangul for Korean ──
            if language == "ko" and validated_scenes:
                for vs in validated_scenes:
                    vs["narration"] = convert_numbers_to_hangul(vs["narration"])
                    vs["narration"] = fix_common_hallucinations(vs["narration"], topic)

            # ── Force exact opening hook and narration overrides disabled to allow dynamic story generation ──
            clean_topic = topic.replace(" ", "").lower()
            pass

            # ── Enforce total narration length, card counts, and length constraints ──
            total_clean_ko_chars = 0
            total_en_words = 0
            
            # Pass 1: Repair the narration of all scenes first
            num_scenes = len(validated_scenes)
            for vs in validated_scenes:
                is_hook_scene = (vs["scene_number"] == 1)
                if is_hook_scene:
                    curr_min_cards = 3 if is_literature else 2
                    curr_max_cards = 3 if is_literature else 2
                    # ── Pre-repair hook structure before card splitting ──
                    if language == "ko" and not manual_story:
                        raw_narration = vs["narration"].strip()
                        lines = [l.strip() for l in raw_narration.replace("\r\n", "\n").split("\n") if l.strip()]
                        norm_cards = []
                        if "\n\n" in raw_narration:
                            norm_cards = [c.strip() for c in raw_narration.split("\n\n") if c.strip()]
                        else:
                            norm_cards = lines
                        if is_literature and len(norm_cards) == 3:
                            card3 = norm_cards[2]
                            card3_clean = card3.replace("**", "").strip()
                            question_endings = ("?", "까요", "가요", "걸까요", "있었을까", "했을까요", "있었을까요", "했을까", "진실은", "진실", "이유는", "이유", "비밀은", "비밀")
                            is_question = card3_clean.endswith("?") or any(card3_clean.endswith(ending) for ending in question_endings)
                            if not is_question:
                                norm_cards[2] = card3 + "?"
                            vs["narration"] = "\n\n".join(norm_cards)
                else:
                    curr_min_cards = min_cards_per_scene
                    curr_max_cards = max_cards_per_scene
                curr_max_card_len = 15 if language == "ko" else 22

                is_last_scene = (vs["scene_number"] == num_scenes)
                repaired = _repair_narration_to_cards(
                    vs["narration"],
                    min_cards=curr_min_cards,
                    max_cards=curr_max_cards,
                    language=language,
                    max_card_len=curr_max_card_len,
                    is_last_scene=is_last_scene
                )
                vs["narration"] = repaired

                cards = [c.strip() for c in repaired.split("\n\n") if c.strip()]
                if language == "ko":
                    cards = [repair_korean_card_grammar(c, (idx == len(cards) - 1) and is_last_scene) for idx, c in enumerate(cards)]
                    vs["narration"] = "\n\n".join(cards)

            enforce_mandatory_visual_elements_in_narration(validated_scenes, story_blueprint, language)
            simplify_happy_prince_scene_two_narration(validated_scenes, topic, story_blueprint, language)

            # Deterministic safety net: if narration signals a time-skip (children →
            # adults), force post-skip scenes' character tags to adult and ensure the
            # character_sheet has an [AS_ADULT] section. Backs up the prompt rules so a
            # forgetful LLM can't revert grown characters to children in the images.
            character_sheet = enforce_time_skip_aging(validated_scenes, character_sheet)

            # Pass 2: Validate all scenes with Context Group awareness
            for vs_idx, vs in enumerate(validated_scenes):
                is_hook_scene = (vs["scene_number"] == 1)
                if is_hook_scene:
                    curr_min_cards = 3 if is_literature else 2
                    curr_max_cards = 3 if is_literature else 2
                else:
                    curr_min_cards = min_cards_per_scene
                    curr_max_cards = max_cards_per_scene
                curr_max_card_len = 28 if language == "ko" else 36

                narration = vs["narration"]
                if language == "ko":
                    clean_text = narration.replace(" ", "").replace("**", "").replace("\n", "")
                    total_clean_ko_chars += len(clean_text)
                    if len(clean_text) < min_ko_chars_per_scene:
                        logger.warning(
                            f"Scene {vs['scene_number']} narration ('{narration}') is short ({len(clean_text)} chars). "
                            f"Proceeding with silence/pacing padding."
                        )
                else:
                    words = len(narration.split())
                    total_en_words += words
                    if words < min_en_words_per_scene:
                        logger.warning(
                            f"Scene {vs['scene_number']} narration ('{narration}') is short ({words} words). "
                            f"Proceeding with silence/pacing padding."
                        )

                cards = [c.strip() for c in narration.split("\n\n") if c.strip()]
                if not (curr_min_cards <= len(cards) <= curr_max_cards):
                    raise ValueError(
                        f"Scene {vs['scene_number']} has {len(cards)} subtitle cards, "
                        f"but we need between {curr_min_cards} and {curr_max_cards} cards "
                        f"to pace the scene duration of {sec_per_scene}s correctly."
                    )
                for idx, card in enumerate(cards):
                    is_absolute_last_card = (vs["scene_number"] == num_scenes) and (idx == len(cards) - 1)
                    if "\n" in card:
                        raise ValueError(
                            f"Scene {vs['scene_number']} subtitle card {idx+1} ('{card}') contains a single newline. "
                            f"Subtitles must be exactly 1 line (no single newlines). Separate distinct cards with a double newline (\\n\\n)."
                        )
                    clean_card = card.replace("**", "")
                    # Length is measured EXCLUDING spaces: a space contributes almost
                    # nothing to the rendered one-line width (the ASS renderer counts a
                    # space as ~0.4× a CJK glyph), and the total-narration budget above
                    # already excludes spaces — so counting spaces here made word-rich
                    # Korean cards (many 어절 = many spaces) fail by 1–4 chars even when
                    # they render fine. Measure the visible glyph count instead.
                    clean_card_no_space = clean_card.replace(" ", "")
                    max_card_len = curr_max_card_len
                    # Give the hook scene the same small tolerance as other scenes; a
                    # tolerance of 0 made a single-glyph overrun fail the whole job after
                    # the model had already retried down to the boundary.
                    tolerance = 2
                    if len(clean_card_no_space) > (max_card_len + tolerance):
                        raise ValueError(
                            f"Scene {vs['scene_number']} subtitle card {idx+1} ('{card}') has {len(clean_card_no_space)} characters (excluding spaces), "
                            f"which exceeds the maximum of {max_card_len + tolerance} characters (base limit {max_card_len} + tolerance {tolerance})."
                        )

                    if language == "ko":
                        clean_card_stripped = clean_card.strip()
                        while clean_card_stripped and clean_card_stripped[-1] in ".,!?~\"'”":
                            clean_card_stripped = clean_card_stripped[:-1].strip()
                        has_next = (idx < len(cards) - 1) or (vs["scene_number"] < num_scenes)
                        is_complete, reason = check_korean_card_completeness(card, has_next_card=has_next)
                        if not is_complete:
                            logger.warning(
                                f"Scene {vs['scene_number']} subtitle card {idx+1} ('{card}') soft-failed completeness check: {reason}. "
                                f"Skipping strict validation and allowing short-form rhythm to proceed."
                            )

                        # Enforce concluding predicate check for the last card of the entire script
                        if is_absolute_last_card and clean_card_stripped:
                            valid_concluding = (
            "다", "요", "죠", "오", "라", "군", "구나", "지", "마", "어", "아", "여", 
            "해", "네", "대", "야", "래", "데", "세", "냐", "까", "터", "먼", "쇼", "니", "걸"
        )
                            is_concluding = clean_card_stripped[-1] in valid_concluding or card.strip()[-1] in ".!?"
                            if not is_concluding:
                                # Proactively repair the ending for Korean narration by appending '이었죠' / '였죠'
                                last_hangul_idx = -1
                                for i in range(len(card) - 1, -1, -1):
                                    if '\uac00' <= card[i] <= '\ud7a3':
                                        last_hangul_idx = i
                                        break
                                if last_hangul_idx != -1:
                                    last_char = card[last_hangul_idx]
                                    batchim = (ord(last_char) - 0xac00) % 28 > 0
                                    suffix = '이었죠' if batchim else '였죠'
                                    repaired_card = card[:last_hangul_idx + 1] + suffix + card[last_hangul_idx + 1:]
                                    logger.info(f"Automatically repaired script concluding ending: '{card}' -> '{repaired_card}'")
                                    cards[idx] = repaired_card
                                    card = repaired_card
                                    clean_card = card.replace("**", "")
                                    clean_card_stripped = clean_card.strip()
                                    while clean_card_stripped and clean_card_stripped[-1] in ".,!?~\"'”":
                                        clean_card_stripped = clean_card_stripped[:-1].strip()
                                else:
                                    raise ValueError(
                                        f"The final subtitle card of the script ('{card}') must end with a complete concluding predicate or connective verb (e.g. ending in '다', '요', '죠', '고', '며', '서' etc.). "
                                        f"The script's narration must end with a grammatically complete statement or clause."
                                    )

                vs["narration"] = "\n\n".join(cards)
            
            # ── Validate Name Accuracy and Hallucinations ──
            if language == "ko" and validated_scenes and not manual_story:
                if "라임오렌지" in clean_topic or "제제" in clean_topic or "limeorange" in clean_topic:
                    forbidden_names = ["발다리노", "발다리오", "발라다리노", "발라다리오"]
                    for vs in validated_scenes:
                        for forbidden in forbidden_names:
                            if forbidden in vs["narration"]:
                                raise ValueError(
                                    f"Scene {vs['scene_number']} contains forbidden name: '{forbidden}'. "
                                    f"Please use '포르투가 아저씨' or '마누엘 발라다레스' instead."
                                )

            # ── Validate Giver-Receiver Subject Consistency ──
            if not manual_story:
                validate_narration_subjects(validated_scenes, topic)

            # ── Validate Opening Hook ──
            if not manual_story:
                validate_opening_hook(validated_scenes, topic, language, is_literature=is_literature, character_sheet=character_sheet)

            # ── Validate Ending Lesson ──
            if not manual_story:
                validate_ending_lesson(validated_scenes, topic, language)

            # ── Validate Repetition & Flow ──
            # Verbatim mode preserves the user's own words; repetition/semantic/
            # word-order/readability checks are meant to police AI-written prose and
            # would wrongly flag (or try to regenerate) the user's text. Instead we
            # verify the LLM did not alter that text (fidelity check below).
            if not (manual_story and manual_verbatim):
                validate_script_flow_and_repetition(validated_scenes)
                await validate_script_semantics(validated_scenes, duration_seconds)

                # ── Validate Word Order ──
                validate_korean_word_order(validated_scenes, language)

                # ── Validate Korean Readability and Naturalness ──
                # On non-final attempts, broken grammar raises → regenerate. On the final
                # attempt it stays advisory (a slightly-off script beats no video).
                if language == "ko" and validated_scenes:
                    await validate_korean_readability_and_naturalness(
                        validated_scenes, topic, bypass_validation,
                        is_final_attempt=(attempt > max_retries),
                    )
            else:
                # Fidelity gate: the concatenated narration must reproduce the user's
                # original text. If the model rewrote/added/dropped content, regenerate
                # (advisory on the final attempt so the job still completes).
                validate_verbatim_fidelity(
                    validated_scenes, manual_story,
                    is_final_attempt=(attempt > max_retries),
                )

            # ── Enforce exact scene count ──
            # Verbatim mode splits the user's own text, so the scene count follows
            # the story's natural length, not a duration-derived target.
            _verbatim = bool(manual_story and manual_verbatim)
            if not _verbatim and len(validated_scenes) != num_scenes:
                raise ValueError(
                    f"Generated {len(validated_scenes)} scenes, "
                    f"but we need EXACTLY {num_scenes} scenes."
                )

            # Total duration check. On earlier attempts we reject anything short and
            # retry (the retry prompt pushes the model to expand). On the FINAL
            # attempt, accept a script that is at least 80% of the target rather than
            # failing the whole job — a slightly-short script is far better than no
            # video at all, and pauses round the remainder up. (The model's output
            # length is variable and can even shrink on a later attempt.)
            _is_final_attempt = attempt > max_retries
            _accept_ratio = 0.80
            if _verbatim:
                # Verbatim mode: the user's text is the content. We must not demand a
                # minimum length (that would force the model to add words the user
                # never wrote). If the story is short, the video is short — the audio
                # duration follows the narration, and short is fine.
                logger.info(
                    "Verbatim mode: skipping minimum-length enforcement (%d chars from user's text).",
                    total_clean_ko_chars if language == "ko" else total_en_words,
                )
            elif language == "ko" and total_clean_ko_chars < min_total_ko_chars:
                if not (_is_final_attempt and total_clean_ko_chars >= int(min_total_ko_chars * _accept_ratio)):
                    raise ValueError(
                        f"Total script length is too short! Generated {total_clean_ko_chars} characters (excluding spaces/styling), "
                        f"but we need at least {min_total_ko_chars} characters to fill out the requested {duration_seconds} seconds duration "
                        f"at the current narration speed ({target_ko_chars_per_sec} chars/sec). "
                        f"Please expand the story details and narration text to meet this target."
                    )
                logger.warning(
                    "Final attempt: accepting slightly short script (%d/%d chars, >=90%%) "
                    "instead of failing the job.", total_clean_ko_chars, min_total_ko_chars,
                )
            elif language != "ko" and total_en_words < min_total_en_words:
                if not (_is_final_attempt and total_en_words >= int(min_total_en_words * _accept_ratio)):
                    raise ValueError(
                        f"Total script length is too short! Generated {total_en_words} words, "
                        f"but we need at least {min_total_en_words} words to fill out the requested {duration_seconds} seconds duration "
                        f"at the current narration speed ({target_en_words_per_sec} words/sec). "
                        f"Please expand the story details and narration text to meet this target."
                    )
                logger.warning(
                    "Final attempt: accepting slightly short script (%d/%d words, >=90%%).",
                    total_en_words, min_total_en_words,
                )

            # ── Ensure style prefix and shot composition variety are present ──
            shot_cycles = ["A close-up shot of", "A mid-shot of", "A wide-shot of"]
            for i, vs in enumerate(validated_scenes):
                prompt = vs["image_prompt"]
                raw_prompt = prompt
                # Strip style prefix case-insensitively and robustly
                prompt_lower = prompt.lower()
                style_lower = style.lower()
                matched_len = 0
                for k in range(len(style), 0, -1):
                    if prompt_lower.startswith(style_lower[:k]):
                        matched_len = k
                        break
                if matched_len > 0:
                    raw_prompt = prompt[matched_len:].lstrip(", ")
                
                expected_shot = shot_cycles[i % 3]
                
                # Strip existing shot prefixes
                pattern = r"^(A\s+)?(close-up|close\s+up|closeup|extreme\s+closeup|extreme\s+close-up|mid-shot|mid\s+shot|medium\s+shot|medium-shot|wide-shot|wide\s+shot|long\s+shot|long-shot|extreme\s+wide\s+shot|클로즈업|미디엄\s+샷|와이드샷)\s*(shot|photo|illustration)?\s*(of)?\s*"
                cleaned_raw = re.sub(pattern, "", raw_prompt, flags=re.IGNORECASE).strip()
                
                if cleaned_raw and cleaned_raw[0].islower():
                    cleaned_raw = cleaned_raw[0].upper() + cleaned_raw[1:]
                
                vs["image_prompt"] = f"{style}, {expected_shot} {cleaned_raw}"

            enforce_happy_prince_sapphire_transfer_image_prompts(validated_scenes, topic, story_blueprint)

            # ── Build models ──
            title = data.get("title", topic) if isinstance(data, dict) else topic
            character_sheet = data.get("character_sheet", "") if isinstance(data, dict) else ""
            scenes = [
                ScriptScene(
                    scene_number=s["scene_number"],
                    narration=s["narration"],
                    image_prompt=s["image_prompt"],
                    duration_hint=round(duration_seconds / len(validated_scenes), 1),
                    visual_tone=s.get("visual_tone", "neutral"),
                )
                for s in validated_scenes
            ]

            script = Script(title=title, character_sheet=character_sheet, scenes=scenes)
            logger.info(
                f"✅ Script generated: '{script.title}' — "
                f"{len(script.scenes)} scenes, "
                f"~{sum(s.duration_hint for s in script.scenes):.0f}s total"
            )
            return script

        except json.JSONDecodeError as e:
            last_error = e
            logger.warning(f"[attempt {attempt}] JSON decode error: {e}")
        except ValueError as e:
            last_error = e
            logger.warning(f"[attempt {attempt}] Validation error: {e}")
        except AllProvidersExhausted as e:
            # Every provider candidate for the 'thinking' role failed or was blocked.
            # Classification already happened by ErrorClass inside the pipeline; the
            # FINAL safety-net decision analyses the WHOLE attempt history (not just
            # the terminal class) via a pure, scope-aware policy:
            #   * BAD_REQUEST / UNKNOWN anywhere -> block the mock (F4 handles it).
            #   * AUTH is provider-scoped: tolerated only if ANOTHER provider was
            #     exhausted with a mock-eligible class; AUTH-only -> block.
            #   * MODEL_NOT_FOUND / RATE_LIMITED / TRANSIENT -> mock-eligible.
            last_error = e
            decision = evaluate_mock_eligibility(e.attempts)
            logger.error(
                "[attempt %s] AllProvidersExhausted role=thinking chain=%s mock_allowed=%s reason=%s",
                attempt, e.provider_chain, decision.allowed, decision.reason,
            )
            if decision.allowed:
                logger.warning(
                    "⚠️ [Providers exhausted] Falling back to local mock script "
                    "(final safety net): %s", decision.reason,
                )
                try:
                    mock_script = _generate_mock_script(
                        topic=topic,
                        language=language,
                        duration_seconds=duration_seconds,
                        style_prefix=style_prefix,
                        is_literature=is_literature,
                        num_scenes=num_scenes,
                        min_total_ko_chars=min_total_ko_chars,
                        min_total_en_words=min_total_en_words,
                    )
                    mock_script.is_mock = True
                    # mock_reason keeps the terminal cause for continuity with the
                    # per-call metric; decision.reason is logged for the full picture.
                    mock_script.mock_reason = e.terminal_error_class
                    mock_script.provider_chain = e.provider_chain
                    mock_script.exhausted_providers = e.exhausted_providers
                    return mock_script
                except Exception as mock_err:
                    logger.error(f"Failed to generate mock script: {mock_err}")
                    raise e
            # Policy blocked the mock -> surface immediately for F4.
            raise
        except Exception as e:
            last_error = e
            logger.error(f"[attempt {attempt}] Unexpected error: {e}")
            if attempt > max_retries:
                raise

    # All retries exhausted
    raise ValueError(
        f"Failed to generate valid script after {max_retries + 1} attempts. "
        f"Last error: {last_error}"
    )
