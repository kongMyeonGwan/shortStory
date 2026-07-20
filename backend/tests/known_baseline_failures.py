"""Known pre-existing test failures (baseline), unrelated to the F1/F2 story-engine work.

Verified by git-stash comparison: with all F1/F2 changes removed, these exact tests
still fail. They were broken before this work started and must NOT be attributed to
F1 (blueprint events), F2 (structural scene importance), or the upcoming F3.

Do not "fix" these inside an F-series change; they belong to separate tracks:
  - happy_prince delivery/consequence reducer (group 1)
  - QA threshold regressions (group 2)
  - Korean subtitle splitting (group 3)

Grouped for triage. Keep this list in sync when a baseline failure is genuinely fixed.

Totals: group1 (6) + group2 (3) + group3 (2) = 11 known baseline failures.

This is a plain registry only. It is intentionally NOT wired into pytest: it does
not skip, xfail, or otherwise hide any failing test. Its sole purpose is to let a
comparison separate NEW_FAILURES from pre-existing ones:

    CURRENT_FAILURES   = failures observed on the current tree
    KNOWN_BASELINE     = all_known_baseline_failures()
    NEW_FAILURES       = CURRENT_FAILURES - KNOWN_BASELINE      # must be 0
    RESOLVED_BASELINE  = KNOWN_BASELINE   - CURRENT_FAILURES    # verify cause before removing
"""

KNOWN_BASELINE_FAILURES = {
    # Group 1 — happy_prince consequence/charity/callback chain not persisted
    "happy_prince_consequence_chain": [
        "tests/test_story_continuity.py::TestStoryContinuity::test_asset_ownership_tracks_ruby_transfer_and_delivery",
        "tests/test_story_continuity.py::TestStoryContinuity::test_consequence_state_tracks_unresolved_and_resolved_charity",
        "tests/test_story_continuity.py::TestStoryContinuity::test_memory_state_tracks_elapsed_scenes_and_callbacks",
        "tests/test_story_continuity.py::TestStoryContinuity::test_theme_state_accumulates_from_events_and_consequences",
        "tests/test_meaning_qa.py::TestMeaningQA::test_meaning_qa_passes_complete_happy_prince",
        "tests/test_final_story_qa.py::TestFinalStoryQA::test_callback_payoffs_are_recorded_when_delivered_and_resolved",
    ],
    # Group 2 — QA no longer flags the intended violation (expects FAIL, gets PASS)
    "qa_threshold_regressions": [
        "tests/test_narrative_pacing_engine.py::TestNarrativePacingEngine::test_repeated_static_tempo_fails",
        "tests/test_scene_transition_qa.py::TestSceneTransitionQA::test_unjustified_time_shift_fails",
        "tests/test_visual_coverage.py::TestVisualCoverageQA::test_prince_face_dominates_fails",
    ],
    # Group 3 — Korean subtitle splitting (conjunction ending / SOV order)
    "korean_subtitle_splitting": [
        "tests/test_subtitle_splitting.py::TestSubtitleSplitting::test_repair_narration_to_cards_conjunction",
        "tests/test_subtitle_splitting.py::TestSubtitleSplitting::test_repair_narration_preserves_korean_sov_order",
    ],
}


def all_known_baseline_failures() -> set[str]:
    return {test for group in KNOWN_BASELINE_FAILURES.values() for test in group}
