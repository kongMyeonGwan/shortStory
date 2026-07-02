import sys
from app.services.pipeline import _split_text_into_phrases

text = "황금과 보석을 모두 나누어주기로 결심했어요"
with open("split_output.txt", "w", encoding="utf-8") as f:
    f.write(repr(_split_text_into_phrases(text, max_len=10)))
