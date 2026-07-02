"""Comprehensive tests for Repetition QA."""
import unittest
from app.models import Script, ScriptScene
from app.services.repetition_qa import build_repetition_qa_report


def _make_script(narrations, prompts=None):
    if prompts is None:
        prompts = [f"unique prompt {i}" for i in range(len(narrations))]
    scenes = [ScriptScene(scene_number=i+1, narration=n, image_prompt=p, duration_hint=6.0) for i, (n, p) in enumerate(zip(narrations, prompts))]
    return Script(title="test", character_sheet="", scenes=scenes)


class TestAdjacentRepetition(unittest.TestCase):
    def test_identical_narration_fails(self):
        script = _make_script(["왕자는 매우 슬펐습니다", "왕자는 매우 슬펐습니다"])
        report = build_repetition_qa_report(script)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("repeated_narration_meaning", {i["rule_id"] for i in report["issues"]})

    def test_different_narration_passes(self):
        script = _make_script(["왕자는 루비를 주었습니다", "제비는 루비를 전달했습니다"])
        report = build_repetition_qa_report(script)
        self.assertEqual(report["status"], "PASS")

    def test_identical_prompt_fails(self):
        script = _make_script(["a", "b"], ["sad prince statue", "sad prince statue"])
        report = build_repetition_qa_report(script)
        self.assertEqual(report["status"], "FAIL")
    def test_distinct_sapphire_removal_prompts_pass_adjacent_goal_check(self):
        prompts = [
            "Close-up of first loss of sight: one empty left sapphire eye socket, the right sapphire still attached and shining, asymmetrical prince statue face, hesitant swallow nearby",
            "Frontal shot of irreversible blindness: both sapphire eye sockets empty, prince statue fully blind, no remaining sight, swallow holding the final sapphire with solemn resolve",
        ]
        script = _make_script(["첫 사파이어 희생", "마지막 사파이어 희생"], prompts)
        report = build_repetition_qa_report(script)
        rule_ids = {issue["rule_id"] for issue in report["issues"]}

        self.assertNotIn("repeated_image_prompt_goal", rule_ids)


class TestNonAdjacentRepetition(unittest.TestCase):
    def test_non_adjacent_overlap_fails(self):
        script = _make_script(["왕자는 도시를 내려다보며 슬퍼했습니다 가난한 사람들", "제비가 루비를 가져갔습니다", "왕자는 도시를 내려다보며 슬퍼했습니다 가난한 사람들"])
        report = build_repetition_qa_report(script)
        self.assertEqual(report["status"], "FAIL")


class TestBlueprintDuplication(unittest.TestCase):
    def test_repeated_purpose_fails(self):
        script = _make_script(["첫", "둘"])
        bp = {"beats": [{"narrative_purpose": "same", "visual_goal": "a"}, {"narrative_purpose": "same", "visual_goal": "b"}]}
        report = build_repetition_qa_report(script, bp)
        self.assertEqual(report["status"], "FAIL")

    def test_repeated_visual_goal_fails(self):
        script = _make_script(["첫", "둘"])
        bp = {"beats": [{"narrative_purpose": "a", "visual_goal": "same"}, {"narrative_purpose": "b", "visual_goal": "same"}]}
        report = build_repetition_qa_report(script, bp)
        self.assertEqual(report["status"], "FAIL")


class TestSemanticClustering(unittest.TestCase):
    def test_three_similar_scenes_cluster(self):
        script = _make_script(["왕자는 슬펐습니다 마음이 아팠습니다", "왕자는 마음이 아팠습니다 슬펐습니다", "왕자는 슬펐습니다 마음이 아팠습니다 눈물"])
        report = build_repetition_qa_report(script)
        self.assertEqual(report["status"], "FAIL")


class TestRoleEmotionAnchorDuplication(unittest.TestCase):
    def test_repeated_scene_role_emotion_anchor_fails(self):
        script = _make_script(["첫 장면", "둘째 장면"])
        bp = {"beats": [
            {"scene_role": "emotion", "emotional_purpose": "sorrow", "visual_anchor": "sad prince"},
            {"scene_role": "emotion", "emotional_purpose": "sorrow", "visual_anchor": "sad prince"},
        ]}
        report = build_repetition_qa_report(script, bp)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("repeated_scene_role_emotion_anchor", {i["rule_id"] for i in report["issues"]})

    def test_role_tuple_passes_when_one_field_differs(self):
        script = _make_script(["첫 장면", "둘째 장면"], ["prompt one", "prompt two"])
        bp = {"beats": [
            {"scene_role": "emotion", "emotional_purpose": "sorrow", "visual_anchor": "sad prince", "narrative_purpose": "a", "visual_goal": "one"},
            {"scene_role": "symbol", "emotional_purpose": "sorrow", "visual_anchor": "sad prince", "narrative_purpose": "b", "visual_goal": "two"},
        ]}
        report = build_repetition_qa_report(script, bp)
        self.assertNotIn("repeated_scene_role_emotion_anchor", {i["rule_id"] for i in report["issues"]})

    def test_legacy_field_fallback_fails(self):
        script = _make_script(["첫 장면", "둘째 장면"])
        bp = {"beats": [
            {"beat_type": "emotion", "emotion": "sorrow", "visual_goal": "sad prince"},
            {"beat_type": "emotion", "emotion": "sorrow", "visual_goal": "sad prince"},
        ]}
        report = build_repetition_qa_report(script, bp)
        self.assertIn("repeated_scene_role_emotion_anchor", {i["rule_id"] for i in report["issues"]})


class TestCleanScripts(unittest.TestCase):
    def test_varied_script_passes(self):
        narrations = [
            "동상이 도시 위에 서 있었습니다",
            "제비가 따뜻한 나라로 떠나려 했습니다",
            "재봉사 여인의 아이가 아팠습니다",
            "루비를 뽑아 전달했습니다",
            "극작가가 추위에 떨고 있었습니다",
            "사파이어 눈을 희생했습니다",
            "성냥팔이 소녀가 울고 있었습니다",
            "금박을 벗겨 나누어 주었습니다",
            "제비가 발밑에서 숨을 거두었습니다",
            "천사가 하늘에서 내려왔습니다",
        ]
        script = _make_script(narrations)
        report = build_repetition_qa_report(script)
        self.assertEqual(report["status"], "PASS")

    def test_summary_has_checks(self):
        script = _make_script(["a", "b"])
        report = build_repetition_qa_report(script)
        self.assertIn("checks_performed", report["summary"])


if __name__ == "__main__":
    unittest.main()
