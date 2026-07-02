"""
CLI Runner — Run the full video pipeline from the command line.

Usage:
  # From a topic (generates script + images + TTS + video)
  python run_pipeline.py --topic "조선시대 궁궐의 비밀" --lang ko --duration 60

  # From a pre-built script JSON file
  python run_pipeline.py --json script.json --lang ko

  # With custom voice
  python run_pipeline.py --topic "space exploration" --lang en --voice-id "pNInz6obpgDQGcFmaJgB"
"""
from __future__ import annotations
import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

# Force UTF-8 encoding for stdout/stderr to avoid Windows CP949 encoding errors with emojis
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from app.config import settings
from app.models import GenerateRequest
from app.services.pipeline import run_pipeline, run_pipeline_from_json

# ── Logging Setup ──
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(levelname)-7s │ %(name)s │ %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("cli")


async def main():
    parser = argparse.ArgumentParser(
        description="AI Short-form Video Pipeline CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--topic", type=str, help="Video topic / keyword")
    parser.add_argument("--json", type=str, help="Path to pre-built script JSON file")
    parser.add_argument("--lang", type=str, default="ko", help="Language code: ko, en, ja, zh")
    parser.add_argument("--duration", type=int, default=60, help="Target duration in seconds")
    parser.add_argument("--voice-id", type=str, default=None, help="ElevenLabs voice ID")
    parser.add_argument("--bgm", type=str, default="moonlight", help="BGM name, or 'none'")
    parser.add_argument("--no-crossfade", action="store_true", help="Disable crossfade transitions")
    parser.add_argument("--crossfade-duration", type=float, default=0.4, help="Crossfade transition duration in seconds")
    parser.add_argument("--visual-style", type=str, default="pixar", help="Visual style selection")

    args = parser.parse_args()

    if not args.topic and not args.json:
        parser.error("Either --topic or --json is required")

    print("=" * 60)
    print("🎬 AI Short-form Video Pipeline")
    print("=" * 60)

    if args.json:
        # ── From JSON mode ──
        json_path = Path(args.json)
        if not json_path.exists():
            print(f"❌ JSON file not found: {json_path}")
            sys.exit(1)

        script_data = json.loads(json_path.read_text(encoding="utf-8"))
        print(f"📋 Script: {script_data.get('title', 'Untitled')}")
        print(f"📐 Scenes: {len(script_data.get('scenes', []))}")
        print(f"🗣️ Voice: {args.voice_id or 'default'}")
        print("-" * 60)

        async for event in run_pipeline_from_json(
            script_data=script_data,
            voice_id=args.voice_id,
            language=args.lang,
            bgm_name=args.bgm,
            use_crossfade=not args.no_crossfade,
            crossfade_duration=args.crossfade_duration,
            visual_style=args.visual_style,
        ):
            _print_event(event)

    else:
        # ── From topic mode ──
        print(f"📝 Topic: {args.topic}")
        print(f"🌐 Language: {args.lang}")
        print(f"⏱️ Duration: {args.duration}s")
        print(f"🎨 Style: {args.visual_style}")
        print(f"🗣️ Voice: {args.voice_id or 'default'}")
        print("-" * 60)

        request = GenerateRequest(
            topic=args.topic,
            language=args.lang,
            duration_seconds=args.duration,
            bgm_name=args.bgm,
            use_crossfade=not args.no_crossfade,
            crossfade_duration=args.crossfade_duration,
            visual_style=args.visual_style,
        )

        async for event in run_pipeline(request, voice_id=args.voice_id):
            _print_event(event)

    print("=" * 60)
    print("🏁 Pipeline finished")


def _print_event(event):
    """Pretty-print an SSE event to the console."""
    icon = {
        "script": "📝",
        "images": "🎨",
        "tts": "🎙️",
        "render": "🎬",
        "completed": "✅",
        "failed": "❌",
    }.get(event.step.value, "📌")

    progress_bar = _progress_bar(event.progress)
    print(f"  {icon} [{progress_bar}] {event.progress:5.1f}% │ {event.message}")

    if event.result_url:
        print(f"  📥 Download: http://localhost:8000{event.result_url}")

    if event.error:
        print(f"  ⚠️  Error: {event.error[:200]}")


def _progress_bar(pct: float, width: int = 30) -> str:
    filled = int(width * pct / 100)
    return "█" * filled + "░" * (width - filled)


if __name__ == "__main__":
    asyncio.run(main())
