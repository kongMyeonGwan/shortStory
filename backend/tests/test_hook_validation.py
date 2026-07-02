import unittest
from app.services.script_generator import validate_opening_hook, validate_ending_lesson

class TestHookValidation(unittest.TestCase):
    def setUp(self):
        self.topic = "젊은 베르테르의 슬픔"
        self.language = "ko"
        self.character_sheet = "[AS_YOUNG_MAN]: 베르테르, 롯테"

    def test_valid_literature_hook(self):
        # 3 cards, Result -> Secret -> Reason, length <= 25, no names, contrast connector, question ending
        scenes = [
            {
                "scene_number": 1,
                "narration": "그는 사랑 때문에 죽었습니다.\n\n그런데 그녀는 그의 연인이 아니었습니다.\n\n왜 그는 모든 것을 포기했을까요?"
            }
        ]
        # Should not raise any exception
        validate_opening_hook(scenes, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)

    def test_valid_diverse_literature_hooks(self):
        # Emotional (감성형)
        scenes_emotional = [
            {
                "scene_number": 1,
                "narration": "아무도 그 아이를 이해하지 못했습니다.\n\n하지만 그는 늘 웃고 다녔습니다.\n\n왜 그는 슬프지 않았을까요?"
            }
        ]
        validate_opening_hook(scenes_emotional, "어린왕자", self.language, is_literature=True, character_sheet="[AS_HERO]: 어린왕자")

        # Philosophical (철학형)
        scenes_philosophical = [
            {
                "scene_number": 1,
                "narration": "어른들은 가장 중요한 것을 보지 못합니다.\n\n하지만 어린 아이들은 쉽게 찾아냅니다.\n\n왜 그런 비밀이 존재할까요?"
            }
        ]
        validate_opening_hook(scenes_philosophical, "어린왕자", self.language, is_literature=True, character_sheet="[AS_HERO]: 어린왕자")

        # Sacrificial (희생형)
        scenes_sacrificial = [
            {
                "scene_number": 1,
                "narration": "자신의 모든 것을 나누어주었습니다.\n\n하지만 몸은 점점 차갑게 식어갔죠.\n\n왜 그는 멈추지 않았을까요?"
            }
        ]
        validate_opening_hook(scenes_sacrificial, "행복한 왕자", self.language, is_literature=True, character_sheet="[AS_HERO]: 행복한 왕자")

    def test_literature_hook_names_warn_without_raising(self):
        # Contains name "베르테르" or "롯테"
        scenes = [
            {
                "scene_number": 1,
                "narration": "베르테르는 사랑 때문에 죽었습니다.\n\n그런데 그녀는 그의 연인이 아니었습니다.\n\n왜 그는 모든 것을 포기했을까요?"
            }
        ]
        validate_opening_hook(scenes, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)

    def test_literature_hook_card_count_warns_without_raising(self):
        # Only 2 cards for literature
        scenes = [
            {
                "scene_number": 1,
                "narration": "그는 사랑 때문에 죽었습니다.\n\n그런데 그녀는 그의 연인이 아니었습니다."
            }
        ]
        validate_opening_hook(scenes, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)

    def test_valid_literature_hook_no_contrast(self):
        # Card 2 doesn't start with a contrast connector - now valid!
        scenes = [
            {
                "scene_number": 1,
                "narration": "그는 사랑 때문에 죽었습니다.\n\n그녀는 그의 연인이 아니었습니다.\n\n왜 그는 모든 것을 포기했을까요?"
            }
        ]
        # Should not raise any exception
        validate_opening_hook(scenes, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)

    def test_literature_hook_no_question_warns_without_raising(self):
        # Card 3 doesn't end with a question mark/ending
        scenes = [
            {
                "scene_number": 1,
                "narration": "그는 사랑 때문에 죽었습니다.\n\n그런데 그녀는 그의 연인이 아니었습니다.\n\n그는 모든 것을 포기했습니다."
            }
        ]
        validate_opening_hook(scenes, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)

    def test_literature_hook_boring_start_warns_without_raising(self):
        # Card 1 has introductory/boring verbs or starting phrases
        scenes = [
            {
                "scene_number": 1,
                "narration": "한 젊은 예술가는 새로운 마을로 이주했어요.\n\n그런데 아름다운 자연 속에서 지냈습니다.\n\n왜 그는 모든 것을 포기했을까요?"
            }
        ]
        validate_opening_hook(scenes, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)

    def test_valid_non_literature_hook(self):
        # 2 cards, Situation -> Shock with contrast connector, length <= 25, no names
        scenes = [
            {
                "scene_number": 1,
                "narration": "모두가 먹이를 찾아 비행했습니다\n\n하지만 그는 다르게 날았습니다."
            }
        ]
        # Should not raise any exception
        validate_opening_hook(scenes, "갈매기의 꿈", self.language, is_literature=False, character_sheet="")

    def test_non_literature_hook_card_count_warns_without_raising(self):
        # 3 cards instead of 2 for non-literature
        scenes = [
            {
                "scene_number": 1,
                "narration": "모두가 먹이를 찾아 비행했습니다\n\n하지만 그는 다르게 날았습니다.\n\n왜 그랬을까요?"
            }
        ]
        validate_opening_hook(scenes, "갈매기의 꿈", self.language, is_literature=False, character_sheet="")

    def test_valid_non_literature_hook_no_contrast(self):
        # Card 2 doesn't start with a contrast connector - now valid!
        scenes = [
            {
                "scene_number": 1,
                "narration": "모두가 먹이를 찾아 비행했습니다\n\n그는 다르게 날았습니다."
            }
        ]
        # Should not raise any exception
        validate_opening_hook(scenes, "갈매기의 꿈", self.language, is_literature=False, character_sheet="")

    def test_valid_hook_with_intermediate_particles(self):
        # Card 1 ending in particle "속에" / "는" / "곁에" / "에서" / "에"
        # is ALLOWED if it has a next card.
        scenes1 = [
            {
                "scene_number": 1,
                "narration": "그는 슬픔 속에\n\n도시를 내려다봤죠\n\n왜 그랬을까요?"
            }
        ]
        validate_opening_hook(scenes1, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)

        scenes2 = [
            {
                "scene_number": 1,
                "narration": "그는\n\n도시를 내려다봤죠\n\n왜 그랬을까요?"
            }
        ]
        validate_opening_hook(scenes2, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)

        scenes3 = [
            {
                "scene_number": 1,
                "narration": "그의 곁에\n\n아무도 없었습니다."
            }
        ]
        validate_opening_hook(scenes3, "갈매기의 꿈", self.language, is_literature=False, character_sheet="")

        scenes4 = [
            {
                "scene_number": 1,
                "narration": "그는 결국 눈물을 흘렸습니다.\n\n하지만 차가운 왕자의 발치에서.\n\n왜 그는 모든 것을 다 주었을까요?"
            }
        ]
        validate_opening_hook(scenes4, "행복한 왕자", self.language, is_literature=True, character_sheet="[AS_HERO]: 행복한 왕자")

        scenes5 = [
            {
                "scene_number": 1,
                "narration": "그는 눈물을 흘렸습니다.\n\n하지만 차가운 왕자의 발치에\n\n따스한 온기가 흘렀을까요?"
            }
        ]
        validate_opening_hook(scenes5, "행복한 왕자", self.language, is_literature=True, character_sheet="[AS_HERO]: 행복한 왕자")

    def test_hook_conjunction_endings_warn_without_raising(self):
        # Card 1 ends with conjunction "그런데"
        scenes = [
            {
                "scene_number": 1,
                "narration": "왕자의 눈물은 그런데\n\n하지만 금과 보석을 왜 주었을까요?"
            }
        ]
        validate_opening_hook(scenes, "갈매기의 꿈", self.language, is_literature=False, character_sheet="")

    def test_valid_hook_with_general_nouns(self):
        # Topic: "행복한 왕자", contains general nouns like "보석", "왕자"
        # Should not raise exception
        scenes = [
            {
                "scene_number": 1,
                "narration": "모든 귀금속과 보석을 잃었습니다.\n\n하지만 그는 왕자의 자리를 잃지 않았죠.\n\n어떻게 그럴 수 있었을까요?"
            }
        ]
        validate_opening_hook(
            scenes, 
            "행복한 왕자", 
            self.language, 
            is_literature=True, 
            character_sheet="[AS_HERO]: 행복한 왕자, 전신이 황금과 보석으로 치장되어 있음"
        )

    def test_hook_registered_name_warns_without_raising(self):
        # Topic: "행복한 왕자", contains exact registered name "행복한 왕자"
        scenes = [
            {
                "scene_number": 1,
                "narration": "행복한 왕자는 보석을 잃었습니다.\n\n하지만 그는 희망을 잃지 않았죠.\n\n어떻게 그럴 수 있었을까요?"
            }
        ]
        validate_opening_hook(
            scenes, 
            "행복한 왕자", 
            self.language, 
            is_literature=True, 
            character_sheet="[AS_HERO]: 행복한 왕자"
        )

    def test_last_hook_card_particle_ending_warns_without_raising(self):
        # The last card of the script ends with particle "에서" and has no next card
        scenes = [
            {
                "scene_number": 1,
                "narration": "그는 결국 눈물을 흘렸습니다.\n\n하지만 차가운 왕자의 발치에서."
            }
        ]
        validate_opening_hook(
            scenes, 
            "행복한 왕자", 
            self.language, 
            is_literature=False, 
            character_sheet="[AS_HERO]: 행복한 왕자"
        )

    def test_valid_ending_lessons(self):
        # 1. Reflection ending with "이타심에서 오는 자*입니다."
        scenes1 = [{"scene_number": 5, "narration": "이타심에서 오는 자*입니다."}]
        validate_ending_lesson(scenes1, "자비", "ko") # Should not raise ValueError

        # 2. Reflection ending with "진정한 행복은 나누는 데 있었습니다."
        scenes2 = [{"scene_number": 5, "narration": "진정한 행복은 나누는 데 있었습니다."}]
        validate_ending_lesson(scenes2, "행복", "ko") # Should not raise ValueError

        # 3. Action ending with "그는 마지막까지 제비를 잊지 않았습니다."
        scenes3 = [{"scene_number": 5, "narration": "그는 마지막까지 제비를 잊지 않았습니다."}]
        validate_ending_lesson(scenes3, "행복한 왕자", "ko") # Should not raise ValueError

        # 4. Action ending with "사랑은 희생 속에서 더욱 빛났습니다."
        scenes4 = [{"scene_number": 5, "narration": "사랑은 희생 속에서 더욱 빛났습니다."}]
        validate_ending_lesson(scenes4, "사랑", "ko") # Should not raise ValueError

    def test_ending_quality_issues_warn_without_raising(self):
        # Ending with dangling particle without punctuation
        scenes1 = [{"scene_number": 5, "narration": "그는 결국 마을에서"}]
        validate_ending_lesson(scenes1, "마을", "ko")

        # Ending with conjunction
        scenes2 = [{"scene_number": 5, "narration": "그는 떠났습니다. 하지만"}]
        validate_ending_lesson(scenes2, "마을", "ko")

        # Incomplete ending
        scenes3 = [{"scene_number": 5, "narration": "그의 아름다운"}]
        validate_ending_lesson(scenes3, "마을", "ko")

    def test_opening_hook_empty_narration_is_structural_error(self):
        scenes = [{"scene_number": 1, "narration": "   "}]
        with self.assertRaises(ValueError) as ctx:
            validate_opening_hook(scenes, self.topic, self.language, is_literature=True, character_sheet=self.character_sheet)
        self.assertIn("must have at least one subtitle card", str(ctx.exception))

    def test_ending_empty_narration_is_structural_error(self):
        scenes = [{"scene_number": 5, "narration": "   "}]
        with self.assertRaises(ValueError) as ctx:
            validate_ending_lesson(scenes, "마을", "ko")
        self.assertIn("must have a valid narration script", str(ctx.exception))

    def test_check_korean_card_completeness(self):
        from app.services.script_generator import check_korean_card_completeness
        
        # 1. Concluding card (no next card):
        # '한때는 호화로운' ends in adjectival modifier, not concluding ending -> should fail
        is_complete, reason = check_korean_card_completeness("한때는 호화로운", has_next_card=False)
        self.assertFalse(is_complete)
        self.assertIn("lacks a verb/predicate ending", reason)
        
        # 2. Card with next card:
        # '한때는 호화로운' should succeed when there is a next card
        is_complete, reason = check_korean_card_completeness("한때는 호화로운", has_next_card=True)
        self.assertTrue(is_complete)
        self.assertIsNone(reason)

        for phrase in ["추운 겨울밤 속에서", "도시의 한복판에서", "높은 탑 위에서"]:
            is_complete, reason = check_korean_card_completeness(phrase, has_next_card=True)
            self.assertTrue(is_complete, f"Failed for phrase: {phrase}")
            self.assertIsNone(reason)

        # 3. Conjunction ending with next card:
        # Should fail even with next card
        is_complete, reason = check_korean_card_completeness("왕자의 눈물은 그런데", has_next_card=True)
        self.assertFalse(is_complete)
        self.assertIn("conjunction", reason)

if __name__ == "__main__":
    unittest.main()
