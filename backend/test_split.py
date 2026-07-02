def split_long_phrase(phrase: str, max_len: int = 13) -> list[str]:
    # 1. Parse phrase into characters with highlight status
    chars = []
    in_bold = False
    i = 0
    while i < len(phrase):
        if phrase[i:i+2] == "**":
            in_bold = not in_bold
            i += 2
        else:
            chars.append((phrase[i], in_bold))
            i += 1
            
    # Calculate visible length (excluding stars)
    visible_len = len(chars)
    if visible_len <= max_len:
        return [phrase]
        
    # Find the best split point
    # We want to split near the middle, preferably at a space.
    # Exclude space at start or end to prevent empty parts.
    space_indices = [idx for idx, (char, _) in enumerate(chars) if char == ' ' and 0 < idx < visible_len - 1]
    
    mid = visible_len / 2
    if space_indices:
        split_idx = min(space_indices, key=lambda x: abs(x - mid))
    else:
        split_idx = int(mid)
        
    part1_chars = chars[:split_idx]
    part2_chars = chars[split_idx:]
    if part2_chars and part2_chars[0][0] == ' ':
        part2_chars = part2_chars[1:]
        
    def reconstruct(char_list):
        result = []
        current_bold = False
        for char, is_bold in char_list:
            if is_bold != current_bold:
                result.append("**")
                current_bold = is_bold
            result.append(char)
        if current_bold:
            result.append("**")
        return "".join(result).strip()
        
    p1 = reconstruct(part1_chars)
    p2 = reconstruct(part2_chars)
    
    res = []
    if p1:
        res.extend(split_long_phrase(p1, max_len))
    if p2:
        res.extend(split_long_phrase(p2, max_len))
    return res

# Test cases
test_cases = [
    "모든 갈매기들은 먹이를 찾으며",
    "모든 갈매기들은 **먹이를 찾으며**",
    "**모든 갈매기들은 먹이를** 찾으며",
    "**아름다운** 장미를 찾아서 떠났습니다",
    "아주길고긴단어하나가있다고가정해봅시다공백없이",
]

for tc in test_cases:
    print(f"Original: {tc}")
    result = split_long_phrase(tc, max_len=10)
    print(f"Split   : {result}")
    print("-" * 40)
