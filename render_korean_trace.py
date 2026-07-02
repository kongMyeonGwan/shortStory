from pathlib import Path
import subprocess

out = Path('backend/outputs/korean_trace_check')
ass = out / 'korean_trace.ass'
mp4 = out / 'korean_trace.mp4'
png = out / 'korean_trace_capture.png'
cmd1 = [
    'ffmpeg', '-y', '-f', 'lavfi', '-i', 'color=c=black:s=1080x1920:d=4',
    '-vf', f"subtitles={ass.as_posix()}",
    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(mp4),
]
cmd2 = ['ffmpeg', '-y', '-ss', '00:00:02', '-i', str(mp4), '-frames:v', '1', str(png)]
for cmd in (cmd1, cmd2):
    print('[FFMPEG_CMD]', ' '.join(cmd))
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    print('[FFMPEG_RC]', res.returncode)
    stderr = res.stderr.decode('utf-8', errors='replace')
    log_path = out / ('ffmpeg_render.log' if cmd is cmd1 else 'ffmpeg_capture.log')
    log_path.write_text(stderr, encoding='utf-8')
    print('[FFMPEG_LOG]', log_path)
    print(stderr[-2000:])
    if res.returncode != 0:
        raise SystemExit(res.returncode)
print('[OUTPUT_MP4]', mp4, mp4.exists(), mp4.stat().st_size if mp4.exists() else 0)
print('[OUTPUT_PNG]', png, png.exists(), png.stat().st_size if png.exists() else 0)
