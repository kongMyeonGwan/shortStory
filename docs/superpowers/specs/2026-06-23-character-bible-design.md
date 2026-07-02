# Character Bible System Design

## Goal

Add a Story Character Bible system so recurring characters keep the same visual identity across all generated scenes. This addresses the current quality issue where the Little Prince, Zeze, and the Happy Prince appear as different people from scene to scene.

## Problem

Current image generation relies on each scene's `image_prompt` plus the generated `character_sheet`. This is not enough because the image model has no memory between calls, and the scene prompts can vary in wording. As a result:

- 어린왕자 changes face, hair, and age across scenes.
- 제제 changes hair, face shape, and body type across scenes.
- 행복한 왕자 sometimes looks like a different person or living child instead of a consistent statue.

The issue is highly visible and more damaging than the current subtitle layout issues.

## Core Principle

Every recurring story character must have a canonical visual identity that is injected into every scene image prompt.

The system must not rely only on GPT generating a good `character_sheet`. The backend should enforce the canonical identity right before image generation.

## Scope

### In Scope

1. Add a Story Character Bible registry for known stories.
2. Start with fixed Bibles for:
   - 어린왕자
   - 나의 라임오렌지나무 / 제제
   - 행복한 왕자
   - 강아지똥
3. Automatically resolve a Bible from the topic.
4. Inject the Bible into script generation context.
5. Inject the Bible into every final image prompt before calling the image model.
6. Preserve scene-specific action, setting, and visual state while enforcing character identity.
7. Add RED tests before implementation.

### Out of Scope for First Pass

1. Reference-image based generation.
2. Image-to-image character locking.
3. Dynamic GPT-created Bible for unknown topics.
4. Changing subtitle P2 behavior.
5. Changing camera movement.

## Recommended Architecture

Use a backend Character Bible registry plus final prompt injection.

```text
topic
  ↓
resolve_character_bible(topic)
  ↓
generate_script(..., character_bible_context)
  ↓
Script.character_sheet + scene.image_prompt
  ↓
generate_single_image(...)
  ↓
apply_character_bible_to_image_prompt(prompt, bible)
  ↓
OpenAI image generation prompt
```

This gives two layers of protection:

1. GPT-4o sees the Bible while writing the script and image prompts.
2. The image model sees the same Bible again in every final scene prompt, even if GPT omitted details.

## New Module

Create:

`backend/app/services/character_bible.py`

Responsibilities:

- Hold fixed Bible definitions.
- Match topic aliases.
- Build compact prompt blocks for script generation.
- Build image prompt suffixes for final image generation.
- Apply negative style constraints.

Proposed public functions:

```python
def resolve_character_bible(topic: str) -> CharacterBible | None:
    ...


def build_character_bible_prompt(bible: CharacterBible) -> str:
    ...


def apply_character_bible_to_image_prompt(prompt: str, bible: CharacterBible | None) -> str:
    ...
```

The first pass can use simple dataclasses or dictionaries. No database is needed.

## Bible Definitions

### 어린왕자

Key: `little_prince`

Aliases:

- 어린왕자
- 어린 왕자
- The Little Prince

Canonical identity:

- 8-year-old small boy
- soft blond hair
- large thoughtful brown eyes
- simple white outfit
- long yellow scarf
- delicate lonely expression
- quiet, poetic posture

Mood:

- poetic
- melancholic
- lonely
- philosophical
- quiet desert and starlit silence

Negative style:

- not overly cute
- not baby-like
- not toddler-like
- not Disney Junior mascot
- not toy-like
- no random outfit changes
- no scarf color changes

### 제제 / 나의 라임오렌지나무

Key: `zeze`

Aliases:

- 나의 라임오렌지나무
- 라임오렌지나무
- 제제
- My Sweet Orange Tree

Canonical identity:

- 5-year-old Brazilian boy
- messy black or very dark brown hair
- slim small body
- warm brown skin
- large expressive eyes
- worn simple shirt and shorts
- barefoot or simple worn shoes
- mischievous but lonely expression

Mood:

- warm
- bittersweet
- poor childhood realism
- fragile innocence
- emotional loneliness

Negative style:

- no blond hair
- no clean rich clothing
- no generic cute boy redesign
- no face shape drift
- no fantasy prince styling

### 행복한 왕자

Key: `happy_prince`

Aliases:

- 행복한 왕자
- The Happy Prince

Canonical identity:

- golden-haired prince statue
- blue eyes
- elegant royal crown
- blue gemstone decorations
- gilded statue body
- fixed sculptural posture
- gentle sorrowful expression
- stone pedestal when appropriate

Material:

- polished gold leaf
- statue surface
- blue sapphire-like jewels

Mood:

- noble
- sorrowful
- sacrificial
- still and iconic

Negative style:

- do not change into a living human boy
- do not remove crown
- do not remove blue jewels
- no casual modern clothes
- no random human redesign

### 강아지똥

Key: `dog_poop`

Aliases:

- 강아지똥
- Doggy Poo

Canonical identity:

- small lump of dog poop made of natural soil-like organic material
- earthy brown texture
- irregular natural shape
- humble and lonely presence
- subtle childlike emotion only if anthropomorphized

Mood:

- lonely
- humble
- sad
- earthy
- warm Korean storybook illustration

Negative style:

- not emoji style
- not glossy toy
- not plastic mascot
- not commercial character design
- not overly funny expression
- not cute poop emoji spiral

## Script Generation Integration

Modify `backend/app/services/script_generator.py` so known topics include a Character Bible block in the generation prompt.

The prompt should instruct:

- The generated `character_sheet` must follow the provided Bible.
- Every `image_prompt` must repeat the canonical appearance for characters in that scene.
- Same character identity has top visual priority over scene variation.
- Scene-specific mood and action can vary, but identity anchors must not vary.

Example script prompt block:

```text
[CHARACTER_BIBLE]
LITTLE_PRINCE:
8-year-old small boy, soft blond hair, large thoughtful brown eyes, simple white outfit, long yellow scarf.
Priority: keep the same face, hair, outfit, scarf color, and age across every scene.
Mood: poetic, melancholic, lonely, philosophical.
Avoid: overly cute baby-like mascot, toy-like style, random outfit changes.
```

## Image Generation Integration

Modify `backend/app/services/image_generator.py` so every final image prompt receives the Bible suffix after scene prompt sanitization and style selection.

The final image prompt should include:

```text
CHARACTER IDENTITY LOCK:
Use the exact same canonical character identity across every scene.
[character details]
Never change age, hair color, eye color, outfit, key accessory, or material identity.
[negative style constraints]
```

This suffix should be appended to every image prompt for known topics.

## Data Flow Choice

Preferred first-pass approach:

- Add optional `topic` parameter to image generation path.
- Resolve Bible from `topic` in both script generation and image generation.

Reason:

- Topic is the most reliable input for choosing the correct Bible.
- It avoids overloading `character_sheet` with hidden markers.
- It keeps future unknown-topic dynamic Bible support straightforward.

Files likely affected:

- `backend/app/services/pipeline.py`
- `backend/app/services/image_generator.py`
- `backend/app/services/script_generator.py`

## Testing Strategy

All production changes must be driven by RED tests first.

### Test File: `backend/tests/test_character_bible.py`

Tests:

1. Known topic aliases resolve to the expected Bible key.
2. Little Prince prompt includes blond hair, brown eyes, white outfit, yellow scarf.
3. Zeze prompt includes black/dark hair, Brazilian boy, age 5, slim body.
4. Happy Prince prompt includes statue, blue eyes, crown, blue gemstones.
5. Dog Poop prompt includes natural soil-like organic material and forbids emoji/plastic mascot style.

### Test File: `backend/tests/test_image_prompt_character_bible.py`

Tests:

1. `apply_character_bible_to_image_prompt()` preserves the original scene prompt.
2. It injects canonical identity anchors.
3. It injects negative style constraints.
4. It does not remove scene-specific action or setting.
5. It does not add `_italic_` or unrelated style behavior.

### Test File: `backend/tests/test_script_generator_character_bible.py`

Tests:

1. A helper-generated script prompt block includes the Bible for known topics.
2. Unknown topics return no fixed Bible block.
3. The prompt states that same-character identity has top visual priority.

### Existing Subtitle Tests

Run after Character Bible work to ensure no regression:

- `tests.test_subtitle_splitting`
- `tests.test_subtitle_preview`
- `tests.test_subtitle_render_smoke`

## Success Criteria

A change is successful when:

1. Known topics resolve to fixed Character Bibles.
2. Every final image prompt for a known topic includes the canonical Bible anchors.
3. The same character's core identity is repeated in every scene prompt.
4. Little Prince prompts reduce cute/Disney Junior direction and emphasize poetic/lonely/philosophical mood.
5. Dog Poop prompts forbid emoji/toy/mascot style and emphasize earthy organic material.
6. Existing P2 subtitle tests still pass.

## Non-Functional Notes

- Keep the first pass simple and deterministic.
- Do not introduce an LLM call just to create the Bible.
- Do not change image model or quality settings.
- Do not implement reference-image generation yet.
- Do not modify subtitle behavior as part of this feature.

## Self-Review

- No placeholders remain.
- The design focuses on one subsystem: character visual consistency.
- It does not conflict with P2 subtitle requirements.
- It keeps the implementation testable without making real OpenAI image calls.
- It starts with four fixed Bibles as requested and leaves dynamic unknown-topic support for later.
