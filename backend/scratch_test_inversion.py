from app.services.script_generator import validate_korean_word_order

scene = {
    "scene_number": 1,
    "narration": "황금과 보석을\n\n결심했어요\n\n모두 나누어주기로"
}

validate_korean_word_order([scene], "ko")

expected = "황금과 보석을\n\n모두 나누어주기로\n\n결심했어요"
if scene["narration"] == expected:
    print("SUCCESS: Auto-repaired inverted word order correctly")
else:
    print(f"FAILED: Expected repaired narration to be:\n{expected}\nBut got:\n{scene['narration']}")

scene2 = {
    "scene_number": 2,
    "narration": "황금과 보석을\n\n모두 나누어주기로\n\n결심했어요"
}
try:
    validate_korean_word_order([scene2], "ko")
    print("SUCCESS: Valid word order passed")
except ValueError as e:
    print(f"FAILED: Rejected valid word order: {e}")

