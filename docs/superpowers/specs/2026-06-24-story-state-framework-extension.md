# Story State Framework Extension Direction

## Goal

The current implementation has a production-ready Happy Prince ruleset, but the long-term direction is a reusable Story State Framework:

```text
StoryRuleset
→ initial_state
→ event_extractors
→ state_reducer
→ prompt_renderer
→ vision_schema
→ drift_rules
→ final_story_rules
```

This keeps one-off story details out of the core pipeline while still allowing each source work to define its own canonical state and QA rules.

## Current state

- `happy_prince` is isolated behind `ruleset == HAPPY_PRINCE_RULESET` in `story_continuity.py`.
- Generic removed-object continuity already exists for simple stories such as object loss/removal.
- Image Vision QA, State Drift QA, Character Consistency QA, and Final Story QA can consume normalized ledger rows, so they are candidates for generic framework services.

## Proposed ruleset interface

Each ruleset should provide:

- `detect(topic, script) -> bool`
- `initial_state() -> dict`
- `extract_events(scene, state_before) -> list[event]`
- `reduce(state, event) -> state`
- `render_prompt(scene_number, state) -> str`
- `vision_observation_schema() -> dict`
- `evaluate_vision(scene_state, observed_state) -> list[issue]`
- `evaluate_state_drift(scene_state, observed_state) -> list[issue]`
- `evaluate_final_story(script, trace, linked_reports) -> list[issue]`

## Candidate story mappings

### 어린왕자

State examples:

- prince age/appearance
- rose relationship/status
- planet/location
- fox friendship/taming state
- snake/desert ending state

Events:

- leaves asteroid
- meets king/businessman/lamp-lighter/geographer
- meets fox
- returns/vanishes in desert

### 우동 한 그릇

State examples:

- family members and ages
- shop location
- bowl count/order amount
- years elapsed
- emotional dignity/poverty state

Events:

- first New Year's Eve visit
- repeated yearly visit
- absence period
- return as grown sons

### 나의 라임오렌지나무

State examples:

- Zeze appearance/age
- Minguinho tree state
- Portuga relationship state
- grief/loss state

Events:

- bonds with Minguinho
- meets Portuga
- relationship deepens
- Portuga dies

### 아낌없이 주는 나무

State examples:

- apples present
- branches present
- trunk present
- stump only
- boy age/life stage

Events:

- gives apples
- gives branches
- gives trunk
- becomes stump

### 성경 스토리

State examples:

- key people and locations
- covenant/object state
- miracle state
- timeline phase
- symbolic items

Events:

- call/journey
- miracle
- betrayal/conflict
- death/resurrection/restoration depending on story

## Implementation recommendation

Do not refactor all Happy Prince code immediately. Instead:

1. Keep the current Happy Prince path stable.
2. Extract interfaces gradually around the existing functions.
3. Add one additional non-Happy-Prince ruleset, such as `giving_tree`, as the first proof that the framework is reusable.
4. Move shared QA report shapes and pipeline calls to ruleset-neutral services.
