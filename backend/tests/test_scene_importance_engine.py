import unittest

from app.services.scene_importance_engine import build_scene_importance_report, normalize_emotion


def _beat(scene, beat_type="setup", act="middle", emotion="hope", scene_role="event", narrative_purpose="something happens", event="ev"):
    return {
        "scene": scene, "scene_id": f"scene_{scene:02d}", "event": event,
        "beat_type": beat_type, "act": act, "emotion": emotion,
        "scene_role": scene_role, "narrative_purpose": narrative_purpose,
    }


def _bp(beats, ruleset="generic"):
    return {"ruleset": ruleset, "beats": beats}


def _row(scene, event="ev"):
    return {"scene_number": scene, "scene_id": f"scene_{scene:02d}", "state": {}, "events": [{"type": event}]}


class TestSceneImportanceHappyPrinceLegacy(unittest.TestCase):
    def test_happy_prince_key_beat_gets_five_stars(self):
        ledger = [{"scene_number": 3, "scene_id": "scene_03", "state": {}, "events": [{"type": "remove_ruby"}]}]
        report = build_scene_importance_report(ledger, _bp([], ruleset="happy_prince"))
        self.assertEqual(report["strategy"], "happy_prince_legacy")
        self.assertEqual(report["scene_results"][0]["star_rating"], 5)
        self.assertEqual(report["scene_results"][0]["candidate_count_hint"], 5)


class TestSceneImportanceGeneric(unittest.TestCase):
    def _score(self, ledger, beats):
        rep = build_scene_importance_report(ledger, _bp(beats))
        return {r["scene_number"]: r for r in rep["scene_results"]}

    def test_A_same_structure_same_score(self):
        # Different event names, identical structural fields -> identical score.
        ledger = [_row(1, "unknown_event_a"), _row(2, "totally_different_event_b")]
        beats = [_beat(1, event="unknown_event_a"), _beat(2, event="totally_different_event_b")]
        res = self._score(ledger, beats)
        self.assertEqual(res[1]["importance_score"], res[2]["importance_score"])

    def test_B_event_name_irrelevant(self):
        # Story-specific names must not change the score when structure is equal.
        names = ["shim_cheong_jumps_into_indangsu", "remove_ruby", "arbitrary_future_story_event"]
        scores = []
        for name in names:
            res = self._score([_row(1, name)], [_beat(1, event=name)])
            scores.append(res[1]["importance_score"])
        self.assertEqual(len(set(scores)), 1)

    def test_C_climax_beats_turn_beats_setup(self):
        ledger = [_row(1), _row(2), _row(3)]
        beats = [_beat(1, beat_type="climax"), _beat(2, beat_type="turn"), _beat(3, beat_type="setup")]
        res = self._score(ledger, beats)
        self.assertGreater(res[1]["importance_score"], res[2]["importance_score"])
        self.assertGreater(res[2]["importance_score"], res[3]["importance_score"])

    def test_D_visual_lingering_below_event(self):
        ledger = [_row(1), _row(2)]
        beats = [_beat(1, scene_role="event"), _beat(2, scene_role="visual_lingering")]
        res = self._score(ledger, beats)
        self.assertGreater(res[1]["importance_score"], res[2]["importance_score"])

    def test_E_emotion_normalization(self):
        self.assertEqual(normalize_emotion("sadness"), "sadness")
        self.assertEqual(normalize_emotion("Visual lingering after event_x: sadness"), "sadness")
        self.assertEqual(normalize_emotion("sadness (distinct scene 2)"), "sadness")
        self.assertEqual(normalize_emotion("Symbolic meaning of x: triumph"), "triumph")

    def test_F_unknown_emotion_scores_zero(self):
        self.assertEqual(normalize_emotion("asdfqwer"), "unknown")
        res = self._score([_row(1)], [_beat(1, emotion="asdfqwer")])
        emo_factor = next(b for b in res[1]["score_breakdown"] if b["factor"] == "emotion")
        self.assertEqual(emo_factor["value"], 0)

    def test_G_narrative_purpose_language_independent(self):
        ko = self._score([_row(1)], [_beat(1, narrative_purpose="심청이 인당수에 몸을 던진다")])
        en = self._score([_row(1)], [_beat(1, narrative_purpose="a completely different sentence")])
        ko_np = next(b for b in ko[1]["score_breakdown"] if b["factor"] == "narrative_purpose")
        en_np = next(b for b in en[1]["score_breakdown"] if b["factor"] == "narrative_purpose")
        self.assertEqual(ko_np["value"], en_np["value"])
        # empty gets 0
        empty = self._score([_row(1)], [_beat(1, narrative_purpose="")])
        empty_np = next(b for b in empty[1]["score_breakdown"] if b["factor"] == "narrative_purpose")
        self.assertEqual(empty_np["value"], 0)

    def test_H_scene_mapping_isolation(self):
        # scene 7's climax beat must not bleed into 6 or 8.
        ledger = [_row(6), _row(7), _row(8)]
        beats = [_beat(6, beat_type="setup"), _beat(7, beat_type="climax"), _beat(8, beat_type="setup")]
        res = self._score(ledger, beats)
        self.assertEqual(res[7]["structural_inputs"]["beat_type"], "climax")
        self.assertEqual(res[6]["structural_inputs"]["beat_type"], "setup")
        self.assertEqual(res[8]["structural_inputs"]["beat_type"], "setup")

    def test_I_blueprint_missing_fallback(self):
        # No blueprint at all -> generic fallback, matched=False, no crash.
        rep = build_scene_importance_report([_row(1), _row(2)], None)
        r0 = rep["scene_results"][0]
        self.assertEqual(r0["strategy"], "generic_structural")
        self.assertFalse(r0["blueprint_match"]["matched"])
        self.assertIn("fallback", r0["reason"].lower())

    def test_I2_missing_beat_for_scene_fallback(self):
        # Blueprint present but this scene has no beat -> that scene falls back only.
        rep = build_scene_importance_report([_row(1), _row(99)], _bp([_beat(1)]))
        by = {r["scene_number"]: r for r in rep["scene_results"]}
        self.assertTrue(by[1]["blueprint_match"]["matched"])
        self.assertFalse(by[99]["blueprint_match"]["matched"])

    def test_score_breakdown_present(self):
        res = self._score([_row(1)], [_beat(1, beat_type="climax", act="middle", scene_role="event", emotion="tragedy")])
        factors = {b["factor"] for b in res[1]["score_breakdown"]}
        self.assertEqual(factors, {"base", "beat_type", "act", "scene_role", "emotion", "narrative_purpose"})

    def test_emotion_not_stronger_than_beat_type(self):
        # A charged emotion must not outweigh beat_type's structural signal.
        max_emotion = max(v for v in __import__("app.services.scene_importance_engine", fromlist=["_EMOTION_INTENSITY"])._EMOTION_INTENSITY.values())
        max_beat = max(v for v in __import__("app.services.scene_importance_engine", fromlist=["_BEAT_TYPE_SCORE"])._BEAT_TYPE_SCORE.values())
        self.assertLessEqual(max_emotion, max_beat)


if __name__ == "__main__":
    unittest.main()
