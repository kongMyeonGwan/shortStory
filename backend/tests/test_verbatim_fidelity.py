import unittest

from app.services.script_generator import validate_verbatim_fidelity, _verbatim_normalize


class TestVerbatimFidelity(unittest.TestCase):
    USER = "마녀가 붉은 사과를 건넸어요. 백설공주는 사과를 먹고 쓰러졌어요. 왕자가 공주를 발견했어요."

    def test_preserved_text_passes(self):
        # Same words, only split into cards/scenes and emphasized — must pass.
        scenes = [
            {"narration": "마녀가 붉은 **사과**를\n\n건넸어요"},
            {"narration": "백설공주는 사과를 먹고\n\n쓰러졌어요"},
            {"narration": "왕자가 공주를\n\n발견했어요"},
        ]
        # Should not raise.
        validate_verbatim_fidelity(scenes, self.USER, is_final_attempt=False)

    def test_rewrite_raises_on_non_final(self):
        scenes = [
            {"narration": "그는 마지막 눈을 뜰 수만 있다면"},
            {"narration": "한 소녀가 독을 삼켰습니다"},
            {"narration": "사랑은 모든 것을 이겼죠"},
        ]
        with self.assertRaises(ValueError):
            validate_verbatim_fidelity(scenes, self.USER, is_final_attempt=False)

    def test_rewrite_is_advisory_on_final(self):
        scenes = [{"narration": "완전히 다른 문장입니다"}]
        # Final attempt: log and accept, do not raise.
        validate_verbatim_fidelity(scenes, self.USER, is_final_attempt=True)

    def test_empty_original_is_noop(self):
        validate_verbatim_fidelity([{"narration": "무엇이든"}], "", is_final_attempt=False)

    def test_normalize_strips_markdown_and_whitespace(self):
        self.assertEqual(_verbatim_normalize("**사과**를\n\n먹고"), "사과를먹고")


if __name__ == "__main__":
    unittest.main()
