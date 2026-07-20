import asyncio
import tempfile
import unittest
from pathlib import Path

from app.models import Script, ScriptScene
from app.services.pipeline import _write_story_continuity_artifacts
from app.services.story_continuity import (
    HAPPY_PRINCE_RULESET,
    build_scene_continuity_prompt,
    build_scene_continuity_prompt_map,
    build_scene_state_ledger,
    build_story_continuity_qa_report,
    build_story_continuity_qa_report_async,
    build_story_state_ledger_artifact,
    build_story_state_timeline_artifact,
    build_story_state_trace,
    extract_story_events,
    format_scene_state_line,
)


class _FakeResponse:
    def __init__(self, text: str):
        self.text = text


class _FakeJudgeClient:
    """Mock AIClient whose LLM judge reports exactly the given issues.

    ``issues`` is a list of {"scene": int, "reason": str} — the Option-A contract
    where the LLM is the primary detector and returns the real contradictions it
    found. Pass [] for a clean story.
    """

    def __init__(self, issues=None):
        self._issues = list(issues or [])
        self.calls = 0
        self.last_messages = None

    async def chat(self, *, role, messages, **kwargs):
        self.calls += 1
        self.last_messages = messages
        import json
        return _FakeResponse(json.dumps({"issues": self._issues}))


class _RaisingClient:
    """Mock AIClient whose judge call always raises (LLM unavailable)."""

    def __init__(self):
        self.calls = 0

    async def chat(self, *, role, messages, **kwargs):
        self.calls += 1
        raise RuntimeError("simulated LLM outage")


class TestStoryContinuity(unittest.TestCase):
    def _script(self, scenes):
        return Script(
            title="행복한 왕자",
            character_sheet="The Happy Prince gold statue with ruby and sapphire eyes. A swallow with blue feathers and white chest.",
            scenes=scenes,
        )

    def test_happy_prince_initial_state(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="행복한 왕자는 금박 동상이었습니다", image_prompt="gold statue [VISUAL_STATE: ruby present, sapphire eyes present, full gold leaf]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")

        self.assertEqual(trace["ruleset"], HAPPY_PRINCE_RULESET)
        first = trace["scene_states"][0]["before"]
        self.assertTrue(first["prince"]["ruby"])
        self.assertTrue(first["prince"]["left_sapphire"])
        self.assertTrue(first["prince"]["right_sapphire"])
        self.assertEqual(first["prince"]["gold_leaf_percent"], 100)
        self.assertTrue(first["swallow"]["alive"])

    def test_scene_state_ledger_uses_machine_readable_flat_state(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="행복한 왕자는 금박 동상이었습니다", image_prompt="gold statue [VISUAL_STATE: ruby present, sapphire eyes present, full gold leaf]"),
            ScriptScene(scene_number=2, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        ledger = build_scene_state_ledger(trace)

        self.assertEqual(ledger[0]["scene_id"], "scene_01")
        self.assertTrue(ledger[0]["state"]["ruby"])
        self.assertFalse(ledger[1]["state"]["ruby"])
        self.assertIn("scene_02 ruby=false", ledger[1]["state_line"])
        self.assertIn("left_sapphire=true", ledger[1]["state_line"])

    def test_format_scene_state_line_matches_requested_shape(self):
        state = {
            "ruby": False,
            "left_sapphire": False,
            "right_sapphire": False,
            "gold_leaf": 10,
            "lead_exposed": True,
            "swallow_alive": True,
        }

        line = format_scene_state_line(9, state)

        self.assertEqual(
            line,
            "scene_09 ruby=false left_sapphire=false right_sapphire=false gold_leaf=10 lead_exposed=true swallow_alive=true",
        )

    def test_story_state_ledger_artifact_contains_final_state(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        artifact = build_story_state_ledger_artifact(trace)

        self.assertEqual(artifact["summary"]["total_scenes"], 1)
        self.assertFalse(artifact["summary"]["final_state"]["ruby"])
        self.assertEqual(artifact["ledger"][0]["scene_id"], "scene_01")

    def test_ruby_removal_persists_and_prompt_contains_absence(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby is removed [VISUAL_STATE: ruby given to poor family]"),
            ScriptScene(scene_number=2, narration="왕자는 조용히 도시를 바라봤습니다", image_prompt="prince statue after donation [VISUAL_STATE: no ruby remains]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        second_state = trace["scene_states"][1]["after"]
        prompt = build_scene_continuity_prompt(2, trace)

        self.assertFalse(second_state["prince"]["ruby"])
        self.assertIn("NO ruby", prompt)
        self.assertIn("must not reappear", prompt)

    def test_sapphire_sequence_removes_both_eyes(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 한쪽 사파이어 눈을 떼어 주었습니다", image_prompt="sapphire eye removed [VISUAL_STATE: one sapphire eye removed]"),
            ScriptScene(scene_number=2, narration="왕자는 남은 사파이어 눈도 주었습니다", image_prompt="second sapphire eye removed [VISUAL_STATE: both sapphire eyes gone]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        final_state = trace["final_state"]
        prompt = build_scene_continuity_prompt(2, trace)

        self.assertFalse(final_state["prince"]["left_sapphire"])
        self.assertFalse(final_state["prince"]["right_sapphire"])
        self.assertIn("Both sapphire eyes are missing", prompt)

    def test_korean_sapphire_sacrifice_narration_transitions_both_eyes(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 사파이어 눈을 첫 번째로 희생했습니다", image_prompt="left sapphire removed [VISUAL_STATE: left sapphire detached, swallow carrying sapphire]"),
            ScriptScene(scene_number=2, narration="두 번째 사파이어 눈도 희생하기로 했어요", image_prompt="right sapphire removed [VISUAL_STATE: right sapphire detached, swallow carrying sapphire]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        ledger = build_scene_state_ledger(trace)

        self.assertFalse(ledger[0]["state"]["left_sapphire"])
        self.assertTrue(ledger[0]["state"]["right_sapphire"])
        self.assertIn("left_sapphire=false", ledger[0]["state_line"])
        self.assertFalse(ledger[1]["state"]["left_sapphire"])
        self.assertFalse(ledger[1]["state"]["right_sapphire"])
        self.assertIn("right_sapphire=false", ledger[1]["state_line"])

    def test_second_sapphire_sent_away_and_blind_prompt_removes_right_sapphire(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 첫 번째 사파이어 눈을 희생했습니다", image_prompt="left sapphire removed [VISUAL_STATE: left sapphire detached]"),
            ScriptScene(scene_number=2, narration="왕자는 두 번째 사파이어를 보냈어요. 이제 아무것도 보이지 않아요", image_prompt="fully blind, both eye sockets empty, swallow holding right blue sapphire [VISUAL_STATE: right sapphire detached]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        ledger = build_scene_state_ledger(trace)

        self.assertFalse(ledger[1]["state"]["right_sapphire"])
        self.assertIn("right_sapphire=false", ledger[1]["state_line"])
        self.assertIn("remove_right_sapphire", {event["type"] for event in ledger[1]["events"]})

    def test_lead_exposed_does_not_trigger_from_lead_heart_with_full_gold(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자의 납 심장은 숨겨져 있었습니다", image_prompt="gold statue [VISUAL_STATE: ruby present, sapphire eyes present, gold leaf intact, lead heart hidden]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        ledger = build_scene_state_ledger(trace)

        self.assertEqual(ledger[0]["state"]["gold_leaf"], 100)
        self.assertFalse(ledger[0]["state"]["lead_exposed"])
        self.assertIn("lead_exposed=false", ledger[0]["state_line"])

    def test_gold_leaf_degradation_reaches_lead_statue(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="황금잎을 떼어 사람들에게 나눠줬습니다", image_prompt="gold leaf removed [VISUAL_STATE: gold leaf reduced]"),
            ScriptScene(scene_number=2, narration="또 금박 장식을 떼어 주었습니다", image_prompt="gold leaf removed [VISUAL_STATE: gold leaf reduced again]"),
            ScriptScene(scene_number=3, narration="남은 금도 모두 사라지고 초라한 납 동상이 되었습니다", image_prompt="lead statue [VISUAL_STATE: lead exposed, almost no gold leaf]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        prompt = build_scene_continuity_prompt(3, trace)

        self.assertLessEqual(trace["final_state"]["prince"]["gold_leaf_percent"], 10)
        self.assertTrue(trace["final_state"]["prince"]["lead_exposed"])
        self.assertIn("mostly dull lead", prompt)
        self.assertIn("Visible dull gray lead", prompt)

    def test_removed_ruby_reappearing_fails_qa(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="왕자는 도시를 봤습니다", image_prompt="a prince statue with a shining ruby on his chest [VISUAL_STATE: ruby present again]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_story_continuity_qa_report(script, trace)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Removed ruby reappeared", {issue["reason"] for issue in report["issues"]})

    def test_removed_ruby_with_recipient_passes_qa(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 가난한 집으로 날아갔습니다", image_prompt="swallow flying toward poor family [VISUAL_STATE: ruby carried by swallow]"),
            ScriptScene(scene_number=3, narration="제비는 루비를 가난한 집에 전했습니다", image_prompt="the prince statue remains in the city while a seamstress holding a ruby smiles, ruby with recipient [VISUAL_STATE: ruby with recipient]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_story_continuity_qa_report(script, trace)

        self.assertEqual(report["status"], "PASS")

    def test_removed_ruby_on_prince_sword_hilt_fails_qa(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="왕자는 도시를 봤습니다", image_prompt="the ruby on prince's sword hilt shines again [VISUAL_STATE: ruby on prince sword hilt]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_story_continuity_qa_report(script, trace)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Removed ruby reappeared", {issue["reason"] for issue in report["issues"]})

    def test_korean_removed_ruby_delivered_to_poor_house_passes_qa(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 가난한 집에 루비를 전했습니다", image_prompt="왕자 동상은 멀리 있고 제비는 가난한 집에 루비를 전했습니다 [VISUAL_STATE: ruby with recipient]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_story_continuity_qa_report(script, trace)

        self.assertEqual(report["status"], "PASS")

    def test_korean_removed_ruby_on_prince_sword_hilt_fails_qa(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="왕자의 검 손잡이에 루비가 다시 빛났습니다", image_prompt="왕자의 검 손잡이에 루비가 다시 빛났습니다 [VISUAL_STATE: ruby on sword hilt]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_story_continuity_qa_report(script, trace)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Removed ruby reappeared", {issue["reason"] for issue in report["issues"]})

    def test_swallow_death_blocks_later_earthly_alive_swallow(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="제비는 죽고 말았습니다", image_prompt="dead swallow [VISUAL_STATE: swallow died]"),
            ScriptScene(scene_number=2, narration="살아있는 제비가 다시 날아왔습니다", image_prompt="living swallow flying in the city [VISUAL_STATE: living swallow]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        report = build_story_continuity_qa_report(script, trace)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Dead swallow appeared alive again", {issue["reason"] for issue in report["issues"]})

    def test_generic_removed_object_reappearing_fails_qa(self):
        script = Script(
            title="아낌없이 주는 나무",
            character_sheet="A tree and a boy",
            scenes=[
                ScriptScene(scene_number=1, narration="소년은 사과를 모두 가져갔습니다", image_prompt="tree after apples removed [VISUAL_STATE: NO apples, branches remain]"),
                ScriptScene(scene_number=2, narration="소년은 돌아왔습니다", image_prompt="a tree full of apples [VISUAL_STATE: apples present]"),
            ],
        )

        trace = build_story_state_trace(script, topic="아낌없이 주는 나무")
        report = build_story_continuity_qa_report(script, trace)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Removed object reappeared: apples", {issue["reason"] for issue in report["issues"]})

    def _snow_white_script(self):
        # Snow White: the witch offers the apple in one scene, the princess eats
        # it in a later scene. The heuristic flags the second mention as a
        # "reappeared removed object" — a false positive the LLM judge must clear.
        return Script(
            title="백설공주",
            character_sheet="A princess and a dwarf",
            scenes=[
                ScriptScene(scene_number=1, narration="마녀는 붉은 사과를 공주에게 건넸습니다", image_prompt="witch offering apple [VISUAL_STATE: forest clearing]"),
                ScriptScene(scene_number=2, narration="공주는 붉은 사과를 먹고 깊은 잠에 빠졌어요", image_prompt="princess lying on the forest floor, a half-eaten red apple beside her [VISUAL_STATE: forest clearing, serene atmosphere]"),
            ],
        )

    def test_heuristic_flags_apple_reappearance_as_candidate(self):
        # The raw heuristic report (no LLM) still flags the apple — that is the
        # candidate the judge is meant to review.
        script = self._snow_white_script()
        report = build_story_continuity_qa_report(script, build_story_state_trace(script, topic="백설공주"))
        self.assertEqual(report["status"], "FAIL")

    def test_judge_dismisses_false_positive_apple(self):
        # Option A: the LLM is the primary detector. It reads the whole story,
        # recognizes the eaten apple as natural recurrence, and reports NO issues —
        # so the heuristic false positive is overridden and the job passes.
        script = self._snow_white_script()
        trace = build_story_state_trace(script, topic="백설공주")
        client = _FakeJudgeClient(issues=[])  # LLM: story is continuous
        report = asyncio.run(build_story_continuity_qa_report_async(script, trace, client))
        self.assertEqual(report["status"], "PASS", report["issues"])
        self.assertTrue(report["judge"]["judged"])
        self.assertEqual(report["judge"]["source"], "llm")
        self.assertEqual(client.calls, 1)  # judged in a single LLM call

    def test_judge_confirms_genuine_contradiction(self):
        # The LLM reports a real contradiction → the job fails. We never ship a
        # story that is actually broken.
        script = self._snow_white_script()
        trace = build_story_state_trace(script, topic="백설공주")
        client = _FakeJudgeClient(issues=[{"scene": 2, "reason": "apple magically restored"}])
        report = asyncio.run(build_story_continuity_qa_report_async(script, trace, client))
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["issues"][0]["rule_id"], "llm_continuity_contradiction")
        self.assertEqual(report["issues"][0]["scene_number"], 2)

    def test_judge_catches_break_heuristic_missed(self):
        # The core Option-A win: a genuine contradiction the KEYWORD heuristic
        # cannot see (a false negative) is still caught, because the LLM scans the
        # full story rather than only reviewing heuristic candidates.
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 평범한 하루를 보냈습니다", image_prompt="ordinary day [VISUAL_STATE: calm town]"),
            ScriptScene(scene_number=2, narration="왕자는 여전히 평온했습니다", image_prompt="calm [VISUAL_STATE: calm town]"),
        ])
        trace = build_story_state_trace(script, topic="행복한 왕자")
        # Heuristic finds nothing here, but the LLM reports a contradiction.
        self.assertEqual(build_story_continuity_qa_report(script, trace)["status"], "PASS")
        client = _FakeJudgeClient(issues=[{"scene": 2, "reason": "state contradicts scene 1"}])
        report = asyncio.run(build_story_continuity_qa_report_async(script, trace, client))
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(client.calls, 1)  # LLM always consulted, even with no candidates

    def test_judge_fails_open_when_llm_unavailable(self):
        # If the judge LLM raises, the report must fall back to the heuristic
        # verdict rather than crash — LLM downtime must never crash a job, and a
        # break the heuristic DID catch must still surface (fail-open, not blind).
        script = self._snow_white_script()
        trace = build_story_state_trace(script, topic="백설공주")
        client = _RaisingClient()
        report = asyncio.run(build_story_continuity_qa_report_async(script, trace, client))
        self.assertEqual(report["status"], "FAIL")  # heuristic candidate kept (fail-open)
        self.assertFalse(report["judge"]["judged"])
        self.assertEqual(report["judge"]["reason"], "judge_error")
        self.assertEqual(report["judge"]["source"], "heuristic_fallback")

    def test_clean_story_passes(self):
        # A continuous story: the LLM reports no issues and the job passes.
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])
        trace = build_story_state_trace(script, topic="행복한 왕자")
        client = _FakeJudgeClient(issues=[])
        report = asyncio.run(build_story_continuity_qa_report_async(script, trace, client))
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(report["judge"]["judged"])

    def test_prompt_map_has_scene_entries(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        prompts = build_scene_continuity_prompt_map(trace)

        self.assertIn(1, prompts)
        self.assertIn("CURRENT SCENE STATE: scene_01", prompts[1])
        self.assertIn("ruby=false", prompts[1])
        self.assertIn("NO ruby", prompts[1])

    def test_asset_ownership_tracks_ruby_transfer_and_delivery(self):
        from app.services.story_continuity import build_story_state_timeline_artifact

        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 루비를 가난한 집의 재봉사에게 전했습니다", image_prompt="ruby delivered [VISUAL_STATE: poor house with ruby]"),
        ])

        timeline = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))

        self.assertEqual(timeline["scene_01"]["asset_state"]["ruby"]["current_holder"], "swallow")
        self.assertEqual(timeline["scene_01"]["asset_state"]["ruby"]["transfer_event"], "remove_ruby")
        self.assertEqual(timeline["scene_02"]["asset_state"]["ruby"]["current_holder"], "poor_woman")
        self.assertEqual(timeline["scene_02"]["asset_state"]["ruby"]["delivery_event"], "deliver_ruby")
        self.assertEqual(timeline["scene_01"]["character_state"]["swallow"]["emotion"], "loyal")
        self.assertEqual(timeline["scene_01"]["character_state"]["prince"]["emotion"], "sorrowful")

    def test_asset_ownership_tracks_sapphire_transfer_and_delivery(self):
        from app.services.story_continuity import build_story_state_timeline_artifact

        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 왼쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="sapphire removed [VISUAL_STATE: left sapphire removed]"),
            ScriptScene(scene_number=2, narration="제비는 사파이어를 가난한 학생에게 전했습니다", image_prompt="sapphire delivered [VISUAL_STATE: student with sapphire]"),
        ])

        timeline = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))

        self.assertEqual(timeline["scene_01"]["asset_state"]["left_sapphire"]["current_holder"], "swallow")
        self.assertEqual(timeline["scene_01"]["asset_state"]["left_sapphire"]["transfer_event"], "remove_left_sapphire")
        self.assertEqual(timeline["scene_02"]["asset_state"]["left_sapphire"]["current_holder"], "student")
        self.assertEqual(timeline["scene_02"]["asset_state"]["left_sapphire"]["delivery_event"], "deliver_left_sapphire")

    def test_ruby_removal_scene_prompt_requires_transfer_visibility(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])

        prompt = build_scene_continuity_prompt(1, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("show the AFTER-REMOVAL state", prompt)
        self.assertIn("all three must be visible in one close-up or mid-shot frame", prompt)
        self.assertIn("living swallow carrying the bright red ruby in its beak or feet", prompt)
        self.assertIn("empty ruby socket", prompt)
        self.assertIn("NO ruby anywhere", prompt)
        self.assertIn("Make the transfer readable at a glance", prompt)
        self.assertIn("Absolutely forbid any ruby still attached to the prince, sword, hilt, body, chest, hands, or crown", prompt)
        self.assertIn("do NOT show the swallow pecking the prince face", prompt)

    def test_happy_prince_ruby_entrusted_scene_updates_ledger_and_prompt(self):
        script = self._script([
            ScriptScene(
                scene_number=1,
                narration="왕자는 결심하고 루비를 제비에게 맡겼어요",
                image_prompt="A mid-shot of The prince statue with a small swallow carefully removing the large red ruby from the sword hilt. [VISUAL_STATE: gold leaf 100% attached, ruby detached, sapphire eyes present]",
            ),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")
        ledger = build_scene_state_ledger(trace)
        prompt = build_scene_continuity_prompt(1, trace)

        self.assertFalse(ledger[0]["state"]["ruby"])
        self.assertIn("remove_ruby", {event["type"] for event in ledger[0]["events"]})
        self.assertIn("ruby=false", ledger[0]["state_line"])
        self.assertIn("no ruby on the sword, hilt, body, chest, hands, crown", prompt)

    def test_happy_prince_ruby_removal_does_not_remove_present_sapphires(self):
        script = self._script([
            ScriptScene(
                scene_number=1,
                narration="왕자는 결심하고 루비를 제비에게 맡겼어요",
                image_prompt="A mid-shot of The prince statue with a small swallow carefully removing the large red ruby from the sword hilt. [VISUAL_STATE: gold leaf 100% attached, ruby detached, sapphire eyes present]",
            ),
        ])

        ledger = build_scene_state_ledger(build_story_state_trace(script, topic="행복한 왕자"))

        self.assertFalse(ledger[0]["state"]["ruby"])
        self.assertTrue(ledger[0]["state"]["left_sapphire"])
        self.assertTrue(ledger[0]["state"]["right_sapphire"])
        self.assertNotIn("remove_sapphire_sequence", {event["type"] for event in ledger[0]["events"]})

    def test_sapphire_removal_scene_prompt_requires_transfer_visibility(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 왼쪽 눈의 사파이어를 떼어 주었습니다", image_prompt="sapphire removed [VISUAL_STATE: left sapphire removed]"),
        ])

        prompt = build_scene_continuity_prompt(1, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("swallow carrying a visible blue sapphire gemstone in its beak", prompt)
        self.assertIn("left eye socket is empty", prompt)

    def test_pipeline_helper_writes_story_continuity_artifacts(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            # Inject a mock judge (no real LLM call) so the test is deterministic.
            trace, report, prompts, ledger = asyncio.run(
                _write_story_continuity_artifacts(
                    script, "행복한 왕자", job_dir,
                    continuity_ai_client=_FakeJudgeClient(issues=[]),
                )
            )

            self.assertEqual(report["status"], "PASS")
            self.assertTrue((job_dir / "story_state_trace.json").exists())
            self.assertTrue((job_dir / "story_state_ledger.json").exists())
            self.assertTrue((job_dir / "story_state_timeline.json").exists())
            self.assertTrue((job_dir / "story_continuity_qa_report.json").exists())
            self.assertIn("story_state_ledger_path", report)
            self.assertIn("story_state_timeline_path", report)
            self.assertTrue((job_dir / "theme_state_timeline.json").exists())
            self.assertTrue((job_dir / "symbol_state_timeline.json").exists())
            self.assertTrue((job_dir / "character_arc_timeline.json").exists())
            self.assertTrue((job_dir / "callback_timeline.json").exists())
            self.assertTrue((job_dir / "emotion_state_timeline.json").exists())
            self.assertIn("theme_state_timeline_path", report)
            self.assertIn("symbol_state_timeline_path", report)
            self.assertIn("character_arc_timeline_path", report)
            self.assertIn("callback_timeline_path", report)
            self.assertIn("emotion_state_timeline_path", report)
            self.assertIn(1, prompts)
            self.assertFalse(ledger[0]["state"]["ruby"])
            self.assertIn("gold", ledger[0]["state"])
            self.assertFalse(trace["final_state"]["prince"]["ruby"])

    def test_story_state_timeline_contains_requested_happy_prince_keys(self):
        from app.services.story_continuity import build_story_state_timeline_artifact

        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])

        timeline = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("scene_01", timeline)
        self.assertFalse(timeline["scene_01"]["ruby"])
        self.assertIn("gold", timeline["scene_01"])
        self.assertIn("gold_leaf", timeline["scene_01"])
        self.assertIn("character_state", timeline["scene_01"])
        self.assertIn("asset_state", timeline["scene_01"])
        self.assertIn("event_state", timeline["scene_01"])
        self.assertIn("emotion_state", timeline["scene_01"])
        self.assertIn("flat_state", timeline["scene_01"])
        self.assertEqual(timeline["scene_01"]["emotion_state"]["swallow"], "loyal")
        self.assertEqual(timeline["scene_01"]["character_state"]["swallow"]["emotion"], "loyal")
        self.assertIn("prince_beauty_level", timeline["scene_01"])

    def test_generic_trace_uses_reusable_framework_buckets(self):
        script = Script(
            title="아낌없이 주는 나무",
            character_sheet="A tree and a boy",
            scenes=[
                ScriptScene(scene_number=1, narration="소년은 사과를 모두 가져갔습니다", image_prompt="tree after apples removed [VISUAL_STATE: NO apples]"),
            ],
        )

        trace = build_story_state_trace(script, topic="아낌없이 주는 나무")
        first_before = trace["scene_states"][0]["before"]
        timeline = build_story_state_timeline_artifact(trace)

        for bucket in ("character_state", "asset_state", "event_state", "emotion_state"):
            self.assertIn(bucket, first_before)
            self.assertIn(bucket, timeline["scene_01"])
        self.assertEqual(first_before["emotion_state"], {})
        self.assertFalse(timeline["scene_01"]["flat_state"]["objects"]["apples"]["present"])

    def test_removed_state_never_regenerates_without_restoration_event(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="도시는 조용했습니다", image_prompt="quiet city [VISUAL_STATE: no ruby remains]"),
        ])

        trace = build_story_state_trace(script, topic="행복한 왕자")

        self.assertFalse(trace["scene_states"][0]["after"]["prince"]["ruby"])
        self.assertFalse(trace["scene_states"][1]["after"]["prince"]["ruby"])
    def test_relationship_state_progresses_and_exports_to_timeline(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자와 제비는 처음 만났습니다", image_prompt="first meeting [VISUAL_STATE: prince and swallow first met]"),
            ScriptScene(scene_number=2, narration="제비는 왕자의 부탁을 들어 루비를 전했습니다", image_prompt="ruby delivered [VISUAL_STATE: swallow helped the prince]"),
            ScriptScene(scene_number=3, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
            ScriptScene(scene_number=4, narration="제비는 왕자를 사랑하고 충성하며 희생했습니다", image_prompt="sacrificial love [VISUAL_STATE: loyal swallow and prince]"),
        ])

        timeline = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))

        first = timeline["scene_01"]["relationship_state"]["prince_swallow"]
        final = timeline["scene_04"]["relationship_state"]["prince_swallow"]
        self.assertTrue(first["met"])
        self.assertEqual(first["bond"], "strangers")
        self.assertGreaterEqual(final["trust_level"], 100)
        self.assertGreaterEqual(final["loyalty_level"], 100)
        self.assertEqual(final["bond"], "sacrificial_love")
        self.assertTrue(final["swallow_committed_to_prince"])
        self.assertIn("relationship_state", timeline["scene_04"])
        self.assertNotIn("relationship_state", timeline["scene_04"]["flat_state"])

    def test_relationship_prompt_injection_for_committed_bond(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
        ])

        prompt = build_scene_continuity_prompt(1, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("visible loyalty and tenderness", prompt)
        self.assertIn("deep emotional bond", prompt)
        self.assertIn("Do not depict them as strangers", prompt)

    def test_relationship_qa_fails_when_committed_bond_is_textually_unrelated(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
            ScriptScene(scene_number=2, narration="제비는 왕자와 상관없는 낯선 존재처럼 멀리 있었습니다", image_prompt="far unrelated swallow [VISUAL_STATE: unrelated stranger far away]"),
        ])

        report = build_story_continuity_qa_report(script, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("happy_prince_relationship_committed_drift", {issue["rule_id"] for issue in report["issues"]})
    def test_memory_state_tracks_elapsed_scenes_and_callbacks(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="도시는 조용했습니다", image_prompt="quiet city [VISUAL_STATE: no ruby remains]"),
            ScriptScene(scene_number=3, narration="제비는 루비를 가난한 집의 재봉사에게 전했습니다", image_prompt="ruby delivered [VISUAL_STATE: poor house with ruby]"),
        ])

        timeline = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))
        memory = timeline["scene_03"]["memory_state"]["ruby_removed"]

        self.assertEqual(memory["scene_number"], 1)
        self.assertEqual(memory["scenes_elapsed"], 2)
        self.assertEqual(memory["event"], "remove_ruby")
        self.assertEqual(memory["callbacks"][0]["event"], "deliver_ruby")
        self.assertNotIn("memory_state", timeline["scene_03"]["flat_state"])

    def test_memory_state_tracks_swallow_commitment_and_growth(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
            ScriptScene(scene_number=2, narration="도시는 밤이 되었습니다", image_prompt="night city"),
            ScriptScene(scene_number=3, narration="도시는 다시 조용했습니다", image_prompt="quiet city"),
        ])

        timeline = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))
        memory = timeline["scene_03"]["memory_state"]["swallow_commitment"]
        swallow = timeline["scene_03"]["character_state"]["swallow"]

        self.assertEqual(memory["scene_number"], 1)
        self.assertEqual(memory["scenes_elapsed"], 2)
        self.assertGreaterEqual(swallow["maturity_level"], 20)

    def test_memory_prompt_mentions_established_absence(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="왕자는 조용히 도시를 바라봤습니다", image_prompt="quiet city [VISUAL_STATE: no ruby remains]"),
        ])

        prompt = build_scene_continuity_prompt(2, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("Story memory: the ruby was removed", prompt)
        self.assertIn("must not visually reset", prompt)

    def test_consequence_state_tracks_unresolved_and_resolved_charity(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 루비를 가난한 집의 재봉사에게 전했습니다", image_prompt="ruby delivered [VISUAL_STATE: poor house with ruby]"),
        ])

        timeline = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))
        first = timeline["scene_01"]["consequence_state"]["ruby_charity"]
        second = timeline["scene_02"]["consequence_state"]["ruby_charity"]

        self.assertFalse(first["resolved"])
        self.assertEqual(first["cause_event"], "remove_ruby")
        self.assertTrue(second["resolved"])
        self.assertEqual(second["delivery_event"], "deliver_ruby")
        self.assertEqual(second["beneficiary"], "poor_child")
        self.assertEqual(second["result"], "poor_child_helped")
        self.assertIn("consequence_state", timeline["scene_02"])
        self.assertNotIn("consequence_state", timeline["scene_02"]["flat_state"])

    def test_gold_leaf_consequence_resolves_to_poor_people_helped(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="황금 조각을 떼어 가난한 사람들에게 나누었습니다", image_prompt="gold leaf removed [VISUAL_STATE: gold leaf removed for poor people]"),
        ])

        consequence = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))["scene_01"]["consequence_state"]["gold_leaf_charity"]

        self.assertTrue(consequence["resolved"])
        self.assertEqual(consequence["beneficiary"], "poor_people")
        self.assertEqual(consequence["result"], "poor_people_helped")

    def test_consequence_prompt_mentions_unresolved_charitable_purpose(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
        ])

        prompt = build_scene_continuity_prompt(1, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("Consequence state", prompt)
        self.assertIn("visible charitable purpose", prompt)

    def test_theme_state_accumulates_from_events_and_consequences(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 루비를 가난한 집의 재봉사에게 전했습니다", image_prompt="ruby delivered [VISUAL_STATE: poor house with ruby]"),
            ScriptScene(scene_number=3, narration="제비는 왕자 곁에 머물기로 했습니다", image_prompt="staying close [VISUAL_STATE: swallow stayed beside the prince]"),
            ScriptScene(scene_number=4, narration="제비는 죽고 말았습니다", image_prompt="dead swallow [VISUAL_STATE: swallow died]"),
            ScriptScene(scene_number=5, narration="하늘의 천사가 왕자와 제비의 영혼을 천국으로 데려갔습니다", image_prompt="heavenly resolution [VISUAL_STATE: heaven and angels]"),
        ])

        timeline = build_story_state_timeline_artifact(build_story_state_trace(script, topic="행복한 왕자"))
        theme = timeline["scene_05"]["theme_state"]

        self.assertGreaterEqual(theme["sacrifice"], 3)
        self.assertGreaterEqual(theme["charity"], 1)
        self.assertGreaterEqual(theme["compassion"], 1)
        self.assertGreaterEqual(theme["love"], 2)
        self.assertGreaterEqual(theme["redemption"], 2)
        self.assertIn("theme_state", timeline["scene_05"])
        self.assertNotIn("theme_state", timeline["scene_05"]["flat_state"])

    def test_theme_prompt_reflects_developed_themes(self):
        script = self._script([
            ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다", image_prompt="ruby removed [VISUAL_STATE: ruby removed]"),
            ScriptScene(scene_number=2, narration="제비는 루비를 가난한 집의 재봉사에게 전했습니다", image_prompt="ruby delivered [VISUAL_STATE: poor house with ruby]"),
        ])

        prompt = build_scene_continuity_prompt(2, build_story_state_trace(script, topic="행복한 왕자"))

        self.assertIn("Theme state", prompt)
        self.assertIn("sacrifice, charity, and compassion", prompt)


class TestGenericBlueprintEvents(unittest.TestCase):
    """F1: generic stories carry blueprint beat events into the trace's scene events."""

    @staticmethod
    def _blueprint(events_by_scene):
        # Minimal blueprint shape consumed by _scene_context_map: beats with scene + event.
        return {
            "ruleset": "generic",
            "beats": [
                {"scene": scene, "event": event, "beat_type": "event", "scene_role": "event"}
                for scene, event in events_by_scene
            ],
        }

    @staticmethod
    def _script(scene_numbers):
        return Script(
            title="generic story",
            character_sheet="",
            scenes=[ScriptScene(scene_number=n, narration="중립적인 서술", image_prompt="a scene") for n in scene_numbers],
        )

    def test_A_generic_single_event_flows_into_trace(self):
        blueprint = self._blueprint([(1, "hero_makes_a_choice")])
        trace = build_story_state_trace(self._script([1]), topic="아무거나", story_blueprint=blueprint)
        events = [e.get("type") for e in trace["scene_states"][0]["events"]]
        self.assertIn("hero_makes_a_choice", events)

    def test_B_future_list_events_preserve_order(self):
        # Current schema is a single string; this guards forward-compat for list events.
        context = {"event": ["first_beat", "second_beat", "third_beat"]}
        events = [e["type"] for e in extract_story_events(
            ScriptScene(scene_number=2, narration="x", image_prompt="y"), "generic", {}, context)]
        self.assertEqual(events[:3], ["first_beat", "second_beat", "third_beat"])

    def test_C_scene_without_event_stays_empty(self):
        blueprint = self._blueprint([(1, "")])  # empty event => no scene event
        trace = build_story_state_trace(self._script([1]), topic="아무거나", story_blueprint=blueprint)
        self.assertEqual(trace["scene_states"][0]["events"], [])

    def test_D_events_are_scene_isolated(self):
        blueprint = self._blueprint([(1, "beat_one"), (2, "beat_two"), (3, "beat_three"), (4, "beat_four")])
        trace = build_story_state_trace(self._script([1, 2, 3, 4]), topic="아무거나", story_blueprint=blueprint)
        by_scene = {ss["scene_number"]: [e.get("type") for e in ss["events"]] for ss in trace["scene_states"]}
        # scene 3's event must not leak into neighbours
        self.assertIn("beat_three", by_scene[3])
        self.assertNotIn("beat_three", by_scene[2])
        self.assertNotIn("beat_three", by_scene[4])

    def test_dedup_blueprint_and_object_events(self):
        # A blueprint event and an object-detection event of the same type collapse to one.
        context = {"event": ["object_transfer", "object_transfer"]}
        events = [e["type"] for e in extract_story_events(
            ScriptScene(scene_number=1, narration="x", image_prompt="y"), "generic", {}, context)]
        self.assertEqual(events.count("object_transfer"), 1)

    def test_happy_prince_ruleset_unaffected(self):
        # E (regression): happy_prince path does not go through the generic merge.
        script = Script(
            title="행복한 왕자",
            character_sheet="",
            scenes=[ScriptScene(scene_number=1, narration="왕자는 루비를 제비에게 주었습니다",
                                image_prompt="ruby removed [VISUAL_STATE: ruby removed]")],
        )
        trace = build_story_state_trace(script, topic="행복한 왕자")
        self.assertEqual(trace["ruleset"], HAPPY_PRINCE_RULESET)
        # ruby removal still tracked exactly as before
        self.assertFalse(trace["final_state"]["prince"]["ruby"])


if __name__ == "__main__":
    unittest.main()
