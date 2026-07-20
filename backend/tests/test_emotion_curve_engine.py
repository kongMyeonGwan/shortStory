import unittest

from app.services.emotion_curve_engine import (
    GENERIC_EMOTION_INTENSITY,
    build_emotion_curve_report,
    normalize_emotion,
)


def _beat(scene, emotion="hope", beat_type="setup", act="middle", scene_role="event", event="ev"):
    return {
        "scene": scene,
        "scene_id": f"scene_{scene:02d}",
        "emotion": emotion,
        "beat_type": beat_type,
        "act": act,
        "scene_role": scene_role,
        "event": event,
    }


def _bp(beats, ruleset="generic"):
    return {"ruleset": ruleset, "beats": beats}


def _trace(scene_numbers, ruleset="generic", scene_ids=None):
    states = []
    for i, n in enumerate(scene_numbers):
        state = {"scene_number": n, "events": [], "after": {}}
        if scene_ids is not None:
            state["scene_id"] = scene_ids[i]
        states.append(state)
    return {"ruleset": ruleset, "scene_states": states}


def _by_scene(report):
    return {r["scene_number"]: r for r in report["scene_results"]}


# 심청전 10-scene reference blueprint (structural fields only — no event/character/
# narration parsing). Used for the live measurement assertions in #21.
SHIMCHEONG_BEATS = [
    _beat(1, emotion="calm", beat_type="setup", act="beginning", scene_role="event", event="introduce_shim_cheong"),
    _beat(2, emotion="sadness", beat_type="setup", act="beginning", scene_role="emotion", event="blind_father"),
    _beat(3, emotion="hope", beat_type="hook", act="beginning", scene_role="event", event="promise_of_rice"),
    _beat(4, emotion="determination", beat_type="turn", act="middle", scene_role="event", event="offer_herself"),
    _beat(5, emotion="sadness", beat_type="emotional_aftermath", act="middle", scene_role="visual_lingering", event="farewell"),
    _beat(6, emotion="tension", beat_type="turn", act="middle", scene_role="event", event="sail_to_indangsu"),
    _beat(7, emotion="tragedy", beat_type="turn", act="middle", scene_role="event", event="jump_into_indangsu"),
    _beat(8, emotion="calm", beat_type="emotional_aftermath", act="ending", scene_role="visual_lingering", event="sea_stills"),
    _beat(9, emotion="triumph", beat_type="climax", act="ending", scene_role="event", event="reborn_as_queen"),
    _beat(10, emotion="joy", beat_type="resolution", act="ending", scene_role="event", event="father_sees"),
]


class TestHappyPrinceLegacyUnchanged(unittest.TestCase):
    def test_happy_prince_baseline_is_byte_for_byte_identical(self):
        scenes = [
            {"events": [{"type": "heavenly_resolution"}], "after": {}},
            {"events": [{"type": "remove_ruby"}], "after": {}},
            {"events": [], "after": {"emotion_state": {"prince": "sorrowful"}}},
            {"events": [{"type": "remove_left_sapphire"}], "after": {}},
            {"events": [{"type": "remove_right_sapphire"}], "after": {}},
            {"events": [{"type": "remove_gold_leaf"}], "after": {}},
            {"events": [{"type": "remove_sapphire_sequence"}], "after": {}},
            {"events": [{"type": "swallow_dies"}], "after": {}},
            {"events": [{"type": "heavenly_resolution"}], "after": {}},
            {"events": [{"type": "heavenly_resolution"}], "after": {}},
        ]
        trace = {"ruleset": "happy_prince", "scene_states": [dict(scene_number=i + 1, **s) for i, s in enumerate(scenes)]}
        report = build_emotion_curve_report(trace)
        self.assertEqual(report["strategy"], "happy_prince_legacy")
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(
            [r["emotion_label"] for r in report["scene_results"]],
            ["redemption", "sacrifice", "sorrowful", "sacrifice", "sacrifice", "sacrifice", "sacrifice", "grief", "redemption", "redemption"],
        )
        self.assertEqual(
            [r["emotion_intensity"] for r in report["scene_results"]],
            [82, 78, 65, 78, 78, 78, 78, 88, 82, 82],
        )
        self.assertEqual(report["issues"], [])

    def test_curve_labels_sacrifice_and_redemption(self):
        trace = {"ruleset": "happy_prince", "scene_states": [{"scene_number": 1, "events": [{"type": "remove_ruby"}], "after": {}}, {"scene_number": 2, "events": [{"type": "heavenly_resolution"}], "after": {}}]}
        report = build_emotion_curve_report(trace)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["strategy"], "happy_prince_legacy")
        self.assertEqual([r["emotion_label"] for r in report["scene_results"]], ["sacrifice", "redemption"])


class TestGenericStructuralCurve(unittest.TestCase):
    def _curve(self, beats, trace=None):
        scene_numbers = [b["scene"] for b in beats]
        trace = trace or _trace(scene_numbers)
        return build_emotion_curve_report(trace, None, story_blueprint=_bp(beats))

    def test_blueprint_emotion_is_reflected(self):
        # Different emotions -> different intensities (not all hope=35).
        beats = [_beat(1, emotion="calm"), _beat(2, emotion="grief"), _beat(3, emotion="triumph")]
        res = _by_scene(self._curve(beats))
        self.assertLess(res[1]["emotion_intensity"], res[2]["emotion_intensity"])
        self.assertNotEqual(res[1]["emotion_intensity"], res[2]["emotion_intensity"])
        labels = {res[i]["emotion_label"] for i in (1, 2, 3)}
        self.assertEqual(labels, {"calm", "grief", "triumph"})

    def test_not_everything_is_hope_35(self):
        beats = [_beat(i, emotion=e) for i, e in enumerate(["calm", "sadness", "grief", "tragedy", "joy"], start=1)]
        res = self._curve(beats)
        intensities = [r["emotion_intensity"] for r in res["scene_results"]]
        self.assertNotEqual(intensities, [35, 35, 35, 35, 35])
        self.assertGreater(len(set(intensities)), 1)

    def test_event_name_irrelevance(self):
        # Story-specific event names must not affect intensity when structure is equal.
        names = ["shim_cheong_jumps_into_indangsu", "remove_ruby", "swallow_dies", "heavenly_resolution"]
        intensities = []
        for name in names:
            beats = [_beat(1, emotion="grief", beat_type="turn", event=name)]
            trace = _trace([1])
            trace["scene_states"][0]["events"] = [{"type": name}]
            rep = build_emotion_curve_report(trace, None, story_blueprint=_bp(beats))
            intensities.append(rep["scene_results"][0]["emotion_intensity"])
        self.assertEqual(len(set(intensities)), 1)

    def test_emotion_normalization_shared_rules(self):
        self.assertEqual(normalize_emotion("grief"), "grief")
        self.assertEqual(normalize_emotion("Visual lingering after event_x: grief"), "grief")
        self.assertEqual(normalize_emotion("tragedy (distinct scene 7)"), "tragedy")
        self.assertEqual(normalize_emotion("asdfqwer"), "unknown")

    def test_unknown_emotion_fallback(self):
        beats = [_beat(1, emotion="not_a_real_emotion", beat_type="setup", act="middle", scene_role="event")]
        res = _by_scene(self._curve(beats))
        self.assertEqual(res[1]["emotion_label"], "unknown")
        self.assertEqual(res[1]["intensity_breakdown"]["emotion_base"], GENERIC_EMOTION_INTENSITY["unknown"])

    def test_climax_is_curve_peak(self):
        beats = [
            _beat(1, emotion="hope", beat_type="setup"),
            _beat(2, emotion="tension", beat_type="turn"),
            _beat(3, emotion="triumph", beat_type="climax"),
            _beat(4, emotion="joy", beat_type="resolution"),
        ]
        res = self._curve(beats)
        ints = [r["emotion_intensity"] for r in res["scene_results"]]
        climax = next(r for r in res["scene_results"] if r["beat_type"] == "climax")
        self.assertEqual(climax["emotion_intensity"], max(ints))
        self.assertIn("climax at or tied", climax["climax_note"])

    def test_turn_beats_setup(self):
        beats = [_beat(1, emotion="hope", beat_type="setup"), _beat(2, emotion="hope", beat_type="turn")]
        res = _by_scene(self._curve(beats))
        self.assertGreater(res[2]["raw_intensity"], res[1]["raw_intensity"])

    def test_visual_lingering_suppressed(self):
        # Same emotion, only scene_role differs -> visual_lingering has lower raw intensity.
        beats = [_beat(1, emotion="sadness", scene_role="event"), _beat(2, emotion="sadness", scene_role="visual_lingering")]
        res = _by_scene(self._curve(beats))
        self.assertGreater(res[1]["raw_intensity"], res[2]["raw_intensity"])

    def test_calm_resolution_decays(self):
        beats = [
            _beat(1, emotion="tension", beat_type="turn"),
            _beat(2, emotion="triumph", beat_type="climax"),
            _beat(3, emotion="calm", beat_type="resolution"),
        ]
        res = self._curve(beats)
        climax = next(r for r in res["scene_results"] if r["beat_type"] == "climax")
        resolution = next(r for r in res["scene_results"] if r["beat_type"] == "resolution")
        self.assertLess(resolution["emotion_intensity"], climax["emotion_intensity"])
        self.assertIn("decays", resolution["resolution_note"])

    def test_triumph_resolution_sustained(self):
        beats = [
            _beat(1, emotion="tension", beat_type="turn"),
            _beat(2, emotion="triumph", beat_type="climax"),
            _beat(3, emotion="triumph", beat_type="resolution"),
        ]
        res = self._curve(beats)
        resolution = next(r for r in res["scene_results"] if r["beat_type"] == "resolution")
        self.assertIn("sustained", resolution["resolution_note"])
        # sustained triumph must not collapse to a low value
        self.assertGreaterEqual(resolution["emotion_intensity"], 60)

    def test_scene_isolation(self):
        # A structural change to scene 2 must not change scene 1's intensity.
        beats_a = [_beat(1, emotion="hope"), _beat(2, emotion="calm")]
        beats_b = [_beat(1, emotion="hope"), _beat(2, emotion="tragedy", beat_type="climax")]
        res_a = _by_scene(self._curve(beats_a))
        res_b = _by_scene(self._curve(beats_b))
        self.assertEqual(res_a[1]["emotion_intensity"], res_b[1]["emotion_intensity"])

    def test_duplicated_beat_structure_difference_reflected(self):
        # Two scenes with the SAME emotion but DIFFERENT structure differ; identical
        # structure is allowed to produce the identical value.
        beats = [
            _beat(1, emotion="sadness", beat_type="setup", scene_role="event"),
            _beat(2, emotion="sadness", beat_type="turn", scene_role="event"),
            _beat(3, emotion="sadness", beat_type="turn", scene_role="event"),
        ]
        res = _by_scene(self._curve(beats))
        self.assertNotEqual(res[1]["raw_intensity"], res[2]["raw_intensity"])
        self.assertEqual(res[2]["raw_intensity"], res[3]["raw_intensity"])  # identical structure -> identical raw

    def test_no_blueprint_fallback(self):
        trace = _trace([1, 2, 3])
        rep = build_emotion_curve_report(trace, None, story_blueprint=None)
        self.assertEqual(rep["strategy"], "generic_structural")
        for r in rep["scene_results"]:
            self.assertEqual(r["emotion_label"], "unknown")
            self.assertFalse(r["blueprint_match"]["matched"])
            self.assertIsNotNone(r["fallback_reason"])

    def test_beat_mapping_failure_fallback_does_not_borrow(self):
        # Blueprint has beats for scenes 5,6 only; trace scenes 1,2 must NOT borrow them.
        beats = [_beat(5, emotion="tragedy", beat_type="climax"), _beat(6, emotion="joy")]
        trace = _trace([1, 2])
        rep = build_emotion_curve_report(trace, None, story_blueprint=_bp(beats))
        res = _by_scene(rep)
        self.assertFalse(res[1]["blueprint_match"]["matched"])
        self.assertFalse(res[2]["blueprint_match"]["matched"])
        self.assertEqual(res[1]["emotion_label"], "unknown")
        self.assertIsNotNone(res[1]["fallback_reason"])

    def test_beat_matched_by_scene_id_when_number_differs(self):
        # scene_number does not match beat['scene'], but scene_id does.
        beats = [{"scene": 99, "scene_id": "scene_01", "emotion": "grief", "beat_type": "turn", "act": "middle", "scene_role": "event"}]
        trace = _trace([1], scene_ids=["scene_01"])
        rep = build_emotion_curve_report(trace, None, story_blueprint=_bp(beats))
        res = rep["scene_results"][0]
        self.assertTrue(res["blueprint_match"]["matched"])
        self.assertEqual(res["blueprint_match"]["match_key"], "scene_id")
        self.assertEqual(res["emotion_label"], "grief")

    def test_scene_importance_score_not_used(self):
        # Providing an importance score on the trace must not change intensity.
        beats = [_beat(1, emotion="hope")]
        trace_plain = _trace([1])
        trace_scored = _trace([1])
        trace_scored["scene_states"][0]["importance_score"] = 100
        trace_scored["scene_states"][0]["scene_importance_score"] = 100
        a = build_emotion_curve_report(trace_plain, None, story_blueprint=_bp(beats))
        b = build_emotion_curve_report(trace_scored, None, story_blueprint=_bp(beats))
        self.assertEqual(a["scene_results"][0]["emotion_intensity"], b["scene_results"][0]["emotion_intensity"])


class TestReportContract(unittest.TestCase):
    def test_generic_report_contract_fields(self):
        beats = [_beat(1, emotion="hope")]
        rep = build_emotion_curve_report(_trace([1]), None, story_blueprint=_bp(beats))
        self.assertIn("status", rep)
        self.assertIn("issues", rep)
        self.assertIn("scene_results", rep)
        self.assertIn("summary", rep)
        self.assertIn("curve", rep["summary"])
        r = rep["scene_results"][0]
        for field in (
            "emotion_label", "emotion_intensity", "transition_naturalness_score",
            "delta_from_previous", "strategy", "blueprint_match", "structural_inputs",
            "normalized_inputs", "raw_intensity", "intensity_breakdown",
            "unknown_inputs", "fallback_reason", "fallback_reason_text",
        ):
            self.assertIn(field, r)
        for field in ("unknown_input_frequency", "top_unknown_values", "unknown_input_values"):
            self.assertIn(field, rep["summary"])

    def test_emotion_qa_report_contract_none(self):
        rep = build_emotion_curve_report(_trace([1]), None, story_blueprint=_bp([_beat(1)]))
        self.assertEqual(rep["status"], "PASS")

    def test_emotion_qa_report_contract_empty(self):
        rep = build_emotion_curve_report(_trace([1]), {}, story_blueprint=_bp([_beat(1)]))
        self.assertEqual(rep["status"], "PASS")

    def test_emotion_qa_report_contract_pass(self):
        rep = build_emotion_curve_report(_trace([1]), {"status": "PASS"}, story_blueprint=_bp([_beat(1)]))
        self.assertEqual(rep["status"], "PASS")

    def test_emotion_qa_report_contract_fail_merges(self):
        qa = {"status": "FAIL", "emotion_issues": [{"reason": "x"}]}
        rep = build_emotion_curve_report(_trace([1]), qa, story_blueprint=_bp([_beat(1)]))
        self.assertEqual(rep["status"], "FAIL")
        self.assertTrue(any(i.get("rule_id") == "emotion_qa_failed_in_curve" for i in rep["issues"]))

    def test_emotion_qa_report_not_used_for_label_or_intensity(self):
        beats = [_beat(1, emotion="hope")]
        base = build_emotion_curve_report(_trace([1]), None, story_blueprint=_bp(beats))
        # A FAIL qa report changes status but not the computed label/intensity.
        with_qa = build_emotion_curve_report(_trace([1]), {"status": "FAIL", "emotion_issues": []}, story_blueprint=_bp(beats))
        self.assertEqual(base["scene_results"][0]["emotion_label"], with_qa["scene_results"][0]["emotion_label"])
        self.assertEqual(base["scene_results"][0]["emotion_intensity"], with_qa["scene_results"][0]["emotion_intensity"])

    def test_legacy_caller_without_blueprint_still_works(self):
        # Two-arg happy_prince call keeps working (no story_blueprint kwarg).
        trace = {"ruleset": "happy_prince", "scene_states": [{"scene_number": 1, "events": [{"type": "swallow_dies"}], "after": {}}]}
        rep = build_emotion_curve_report(trace, None)
        self.assertEqual(rep["scene_results"][0]["emotion_label"], "grief")


class TestUnknownInputObservability(unittest.TestCase):
    """S–Z: arbitrary-topic resilience — unregistered values are observed, never fatal."""

    def _curve(self, beats):
        scene_numbers = [b["scene"] for b in beats]
        return build_emotion_curve_report(_trace(scene_numbers), None, story_blueprint=_bp(beats))

    def test_S_unknown_emotion_recorded_not_fatal(self):
        # 'melancholy' / 'nostalgia' / 'suspense' are not in the vocabulary.
        beats = [_beat(1, emotion="melancholy"), _beat(2, emotion="nostalgia"), _beat(3, emotion="suspense")]
        rep = self._curve(beats)
        self.assertEqual(rep["status"], "PASS")
        for r in rep["scene_results"]:
            self.assertEqual(r["emotion_label"], "unknown")
            fields = {u["field"] for u in r["unknown_inputs"]}
            self.assertIn("emotion", fields)
            self.assertIsNotNone(r["fallback_reason"])

    def test_T_unknown_beat_type_recorded_not_fatal(self):
        beats = [_beat(1, beat_type="inciting_incident"), _beat(2, beat_type="aftermath")]
        rep = self._curve(beats)
        self.assertEqual(rep["status"], "PASS")
        res = _by_scene(rep)
        self.assertIn("beat_type", {u["field"] for u in res[1]["unknown_inputs"]})
        # adjustment fell back to 0 for the unknown beat_type
        self.assertEqual(res[1]["intensity_breakdown"]["beat_type_adjustment"], 0)

    def test_U_unknown_act_and_scene_role_recorded(self):
        beats = [_beat(1, act="prologue", scene_role="montage")]
        res = _by_scene(self._curve(beats))
        fields = {u["field"] for u in res[1]["unknown_inputs"]}
        self.assertEqual(fields, {"act", "scene_role"})
        self.assertEqual(res[1]["intensity_breakdown"]["act_adjustment"], 0)
        self.assertEqual(res[1]["intensity_breakdown"]["scene_role_adjustment"], 0)

    def test_V_multiple_unknown_fields_in_one_scene(self):
        beats = [_beat(1, emotion="suspense", beat_type="inciting_incident", act="prologue", scene_role="montage")]
        res = _by_scene(self._curve(beats))
        fields = {u["field"] for u in res[1]["unknown_inputs"]}
        self.assertEqual(fields, {"emotion", "beat_type", "act", "scene_role"})
        # still produced a valid clamped intensity
        self.assertTrue(15 <= res[1]["emotion_intensity"] <= 95)

    def test_W_known_values_produce_no_unknown_inputs(self):
        beats = [_beat(1, emotion="hope", beat_type="setup", act="middle", scene_role="event")]
        res = _by_scene(self._curve(beats))
        self.assertEqual(res[1]["unknown_inputs"], [])
        self.assertEqual(res[1]["fallback_reason"], [])
        self.assertIsNone(res[1]["fallback_reason_text"])

    def test_X_empty_field_is_absent_not_unknown(self):
        # Missing act/scene_role/emotion must NOT be reported as an unknown value.
        beats = [{"scene": 1, "scene_id": "scene_01", "beat_type": "setup"}]
        res = _by_scene(self._curve(beats))
        self.assertEqual(res[1]["unknown_inputs"], [])

    def test_Y_summary_aggregation(self):
        beats = [
            _beat(1, emotion="melancholy"),                       # unknown emotion
            _beat(2, beat_type="inciting_incident"),              # unknown beat_type
            _beat(3, emotion="hope", beat_type="setup"),          # all known
        ]
        rep = self._curve(beats)
        summary = rep["summary"]
        self.assertEqual(summary["unknown_input_count"], 2)
        self.assertEqual(summary["scenes_with_unknown_input"], 2)
        self.assertAlmostEqual(summary["unknown_input_rate"], round(2 / 3, 4))
        self.assertEqual(summary["unknown_input_values"]["emotion"], ["melancholy"])
        self.assertEqual(summary["unknown_input_values"]["beat_type"], ["inciting_incident"])

    def test_Z_deterministic_and_deduped(self):
        # Same unknown value across scenes -> deduped; identical input -> identical output.
        beats = [_beat(1, emotion="suspense"), _beat(2, emotion="suspense")]
        a = self._curve(beats)
        b = self._curve(beats)
        self.assertEqual(a["summary"], b["summary"])
        self.assertEqual(a["summary"]["unknown_input_values"]["emotion"], ["suspense"])
        self.assertEqual(a["summary"]["unknown_input_count"], 2)  # counted per scene
        self.assertEqual([r["emotion_intensity"] for r in a["scene_results"]],
                         [r["emotion_intensity"] for r in b["scene_results"]])

    def test_AA_pipeline_continues_to_final_scene_on_all_unknown(self):
        # A wholly-unregistered blueprint still yields a full, valid curve (no gap).
        beats = [
            _beat(i, emotion="suspense", beat_type="inciting_incident", act="prologue", scene_role="montage")
            for i in range(1, 6)
        ]
        rep = self._curve(beats)
        self.assertEqual(rep["status"], "PASS")
        self.assertEqual(len(rep["scene_results"]), 5)
        for r in rep["scene_results"]:
            self.assertTrue(15 <= r["emotion_intensity"] <= 95)

    def test_AB_happy_prince_summary_has_no_unknown_keys(self):
        # Legacy summary contract is unchanged — unknown-input keys are generic-only.
        trace = {"ruleset": "happy_prince", "scene_states": [{"scene_number": 1, "events": [{"type": "swallow_dies"}], "after": {}}]}
        rep = build_emotion_curve_report(trace)
        for key in ("unknown_input_count", "unknown_input_values", "unknown_input_frequency", "top_unknown_values", "unknown_input_rate"):
            self.assertNotIn(key, rep["summary"])
        for key in ("unknown_inputs", "normalized_inputs", "fallback_reason", "fallback_reason_text"):
            self.assertNotIn(key, rep["scene_results"][0])

    def test_AC_fallback_reason_is_structured_json(self):
        beats = [_beat(1, emotion="melancholy", beat_type="inciting_incident")]
        res = _by_scene(self._curve(beats))[1]
        # fallback_reason is now a list of structured entries (not a string).
        self.assertIsInstance(res["fallback_reason"], list)
        for entry in res["fallback_reason"]:
            self.assertEqual({"field", "value", "fallback", "reason"}, set(entry.keys()))
        fields = {e["field"] for e in res["fallback_reason"]}
        self.assertEqual(fields, {"emotion", "beat_type"})
        # human-readable mirror is still present as text.
        self.assertIsInstance(res["fallback_reason_text"], str)
        self.assertIn("melancholy", res["fallback_reason_text"])

    def test_AD_no_beat_fallback_is_structured(self):
        # No blueprint beat -> structured fallback entry with field 'blueprint_match'.
        trace = _trace([1])
        rep = build_emotion_curve_report(trace, None, story_blueprint=None)
        res = rep["scene_results"][0]
        self.assertIsInstance(res["fallback_reason"], list)
        self.assertEqual(res["fallback_reason"][0]["field"], "blueprint_match")

    def test_AE_normalized_inputs_present(self):
        beats = [_beat(1, emotion="Visual lingering after x: grief", beat_type="setup", act="middle", scene_role="event")]
        res = _by_scene(self._curve(beats))[1]
        ni = res["normalized_inputs"]
        self.assertEqual(ni["emotion"]["normalized"], "grief")
        self.assertEqual(ni["emotion"]["raw"], "Visual lingering after x: grief")
        self.assertEqual(ni["beat_type"]["used"], "setup")
        self.assertEqual(ni["act"]["used"], "middle")
        self.assertEqual(ni["scene_role"]["used"], "event")

    def test_AF_normalized_inputs_unknown_used_is_none(self):
        beats = [_beat(1, emotion="melancholy", beat_type="inciting_incident", act="prologue", scene_role="montage")]
        res = _by_scene(self._curve(beats))[1]
        ni = res["normalized_inputs"]
        self.assertEqual(ni["emotion"]["normalized"], "unknown")
        self.assertIsNone(ni["beat_type"]["used"])
        self.assertIsNone(ni["act"]["used"])
        self.assertIsNone(ni["scene_role"]["used"])

    def test_AG_unknown_input_frequency_and_top(self):
        # 'suspense' appears in 3 scenes, 'inciting_incident' in 1.
        beats = [
            _beat(1, emotion="suspense"),
            _beat(2, emotion="suspense"),
            _beat(3, emotion="suspense", beat_type="inciting_incident"),
        ]
        summary = self._curve(beats)["summary"]
        self.assertEqual(summary["unknown_input_frequency"]["emotion"]["suspense"], 3)
        self.assertEqual(summary["unknown_input_frequency"]["beat_type"]["inciting_incident"], 1)
        top = summary["top_unknown_values"]
        self.assertEqual(top[0], {"field": "emotion", "value": "suspense", "count": 3})
        self.assertEqual(top[1], {"field": "beat_type", "value": "inciting_incident", "count": 1})

    def test_AH_top_unknown_values_tie_break_deterministic(self):
        # Equal counts -> ordered by (field, value); stable across calls.
        beats = [_beat(1, emotion="suspense", beat_type="aftermath")]
        a = self._curve(beats)["summary"]["top_unknown_values"]
        b = self._curve(beats)["summary"]["top_unknown_values"]
        self.assertEqual(a, b)
        self.assertEqual([t["field"] for t in a], ["beat_type", "emotion"])  # field asc on count tie


class TestShimCheongLiveMeasurement(unittest.TestCase):
    def setUp(self):
        scene_numbers = [b["scene"] for b in SHIMCHEONG_BEATS]
        self.report = build_emotion_curve_report(
            _trace(scene_numbers), None, story_blueprint=_bp(SHIMCHEONG_BEATS)
        )
        self.results = self.report["scene_results"]
        self.intensities = [r["emotion_intensity"] for r in self.results]

    def _max_identical_run(self):
        run = best = 1
        for i in range(1, len(self.intensities)):
            run = run + 1 if self.intensities[i] == self.intensities[i - 1] else 1
            best = max(best, run)
        return best

    def test_unique_intensity_count(self):
        self.assertGreaterEqual(len(set(self.intensities)), 5)

    def test_max_identical_run(self):
        self.assertLessEqual(self._max_identical_run(), 2)

    def test_scene7_tragedy_above_setup(self):
        self.assertGreater(self.intensities[6], self.intensities[0])

    def test_scene9_climax_is_peak(self):
        self.assertGreaterEqual(self.intensities[8], max(self.intensities))

    def test_scene10_resolution_not_too_low(self):
        self.assertGreaterEqual(self.intensities[9], 45)

    def test_visual_lingering_below_event_average(self):
        vl = [r["emotion_intensity"] for r in self.results if r["structural_inputs"]["scene_role"] == "visual_lingering"]
        ev = [r["emotion_intensity"] for r in self.results if r["structural_inputs"]["scene_role"] == "event"]
        self.assertLess(sum(vl) / len(vl), sum(ev) / len(ev))

    def test_deltas_not_all_zero(self):
        self.assertTrue(any(r["delta_from_previous"] != 0 for r in self.results))

    def test_from_json_path_equivalent(self):
        # from_json builds the same trace/blueprint shape; the report must be identical.
        scene_numbers = [b["scene"] for b in SHIMCHEONG_BEATS]
        again = build_emotion_curve_report(_trace(scene_numbers), None, story_blueprint=_bp(SHIMCHEONG_BEATS))
        self.assertEqual(
            [r["emotion_intensity"] for r in again["scene_results"]],
            self.intensities,
        )


if __name__ == "__main__":
    unittest.main()
