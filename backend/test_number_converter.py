import re

def convert_numbers_to_hangul(text: str) -> str:
    native_units = {
        "살": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열",
            11: "열한", 12: "열두", 13: "열세", 14: "열네", 15: "열다섯",
            16: "열여섯", 17: "열일곱", 18: "열여덟", 19: "열아홉", 20: "스물",
            30: "서른", 40: "마흔", 50: "쉰"
        },
        "그릇": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        },
        "개": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        },
        "명": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        },
        "마리": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        },
        "번": {
            1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯",
            6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"
        }
    }

    sino_units = ["년", "초", "분", "월", "일", "세"]

    def int_to_sino(num: int) -> str:
        sino_digits = ["", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"]
        if num == 0:
            return "영"
        if num < 10:
            return sino_digits[num]
        if num < 100:
            ten = num // 10
            one = num % 10
            ten_str = "십" if ten == 1 else sino_digits[ten] + "십"
            one_str = sino_digits[one]
            return ten_str + one_str
        if num < 1000:
            hundred = num // 100
            rem = num % 100
            hundred_str = "백" if hundred == 1 else sino_digits[hundred] + "백"
            return hundred_str + (int_to_sino(rem) if rem > 0 else "")
        return str(num)

    def int_to_native(num: int, unit: str) -> str:
        mapping = native_units.get(unit, {})
        if num in mapping:
            return mapping[num]
        
        if 20 < num < 30:
            return "스물" + mapping.get(num % 10, "")
        if 30 < num < 40:
            return "서른" + mapping.get(num % 10, "")
        if 40 < num < 50:
            return "마흔" + mapping.get(num % 10, "")
        if 50 < num < 60:
            return "쉰" + mapping.get(num % 10, "")
            
        return str(num)

    def replacer(match):
        num_str = match.group(1)
        unit = match.group(2)
        num = int(num_str)
        
        if unit in native_units:
            converted = int_to_native(num, unit)
            return f"{converted}{unit}" if converted != num_str else match.group(0)
        elif unit in sino_units:
            converted = int_to_sino(num)
            return f"{converted}{unit}" if converted != num_str else match.group(0)
        return match.group(0)

    pattern = re.compile(r"(\d+)\s*(살|그릇|개|명|마리|번|년|초|분|월|일)")
    return pattern.sub(replacer, text)

# Test cases
test_cases = [
    ("5살 소년은 나무와 대화를 했습니다.", "다섯살 소년은 나무와 대화를 했습니다."),
    ("그들은 1그릇만 주문했습니다.", "그들은 한그릇만 주문했습니다."),
    ("3년이 지났습니다.", "삼년이 지났습니다."),
    ("3초간 침묵이 흘렀습니다.", "삼초간 침묵이 흘렀습니다."),
    ("30년 후 그는 늙은이가 되었습니다.", "삼십년 후 그는 늙은이가 되었습니다."),
    ("우리는 2명입니다.", "우리는 두명입니다."),
    ("10마리의 물고기가 있습니다.", "열마리의 물고기가 있습니다.")
]

for idx, (src, expected) in enumerate(test_cases):
    res = convert_numbers_to_hangul(src)
    assert res == expected, f"Failed case {idx}: got '{res}', expected '{expected}'"
    print(f"Passed case {idx}: '{src}' -> '{res}'")
