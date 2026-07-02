import asyncio
import sys
from pathlib import Path

# Add current dir to python path
sys.path.append(str(Path(__file__).parent))

from app.services.script_generator import generate_script, analyze_topic_essence

async def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    topic = "나의 라임오렌지나무 이야기 만들어줘"
    print(f"1. Analyzing topic essence for: {topic}...")
    essence_md = await analyze_topic_essence(topic, "ko")
    print("Essence analysis successful. Output preview:")
    print(essence_md[:300])
    print("-" * 50)
    
    print("2. Generating script using the essence...")
    try:
        script = await generate_script(
            topic=topic,
            language="ko",
            duration_seconds=60,
            essence=essence_md
        )
        print("🎉 Script generation and validation SUCCESSFUL!")
        print(f"Title: {script.title}")
        print(f"Scenes count: {len(script.scenes)}")
        for scene in script.scenes:
            print(f"\nScene {scene.scene_number} ({scene.visual_tone}):")
            print(f"Narration:\n{scene.narration}")
            print(f"Image Prompt: {scene.image_prompt}")
    except Exception as e:
        print(f"❌ Script generation FAILED with error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())
