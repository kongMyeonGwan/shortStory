from pathlib import Path
import logging
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'backend'))
logging.basicConfig(level=logging.INFO, format='%(message)s')

from app.services.pipeline import _split_text_into_phrases, _align_subtitles
from app.utils.ffmpeg_helpers import SubtitleSpec, write_ass_file

text = '행복한 왕자는\n\n제비를 불러\n\n가난한 사람들을 도왔습니다'
print('[TRACE_SCRIPT] input ascii=', ascii(text))
print('[TRACE_SCRIPT] input codepoints=', [hex(ord(ch)) for ch in text[:8]])
phrases = _split_text_into_phrases(text, max_len=18)
aligned = _align_subtitles(text=text, phrases=phrases, alignment=None, total_duration=4.0)
subtitles = [SubtitleSpec(text=a['text'], start_time=a['start'], end_time=a['end']) for a in aligned]
print('[TRACE_SCRIPT] phrases repr=', repr(phrases))
print('[TRACE_SCRIPT] phrases ascii=', ascii(phrases))
print('[TRACE_SCRIPT] subtitles repr=', repr([s.text for s in subtitles]))
out = Path('backend/outputs/korean_trace_check')
out.mkdir(parents=True, exist_ok=True)
ass = out / 'korean_trace.ass'
write_ass_file(subtitles, 'neutral', ass)
print('[TRACE_SCRIPT] ass path=', ass)
print('[TRACE_SCRIPT] ass readback repr=', repr(ass.read_text(encoding='utf-8-sig')))
