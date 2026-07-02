from app.services.pipeline import _split_text_into_phrases

text = "그는 **사랑 때문에** 죽었습니다.\n\n그런데 그녀는 **그의 연인이** 아니었습니다.\n\n왜 그는 **모든 것을** 포기했을까요?"
print("Split result:")
print(_split_text_into_phrases(text, max_len=8))
