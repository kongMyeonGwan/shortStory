import asyncio
import sys
import logging

from app.services.script_generator import validate_korean_readability_and_naturalness

logging.basicConfig(level=logging.INFO, stream=sys.stdout)

async def test_validator():
    scenes = [
        {
            "scene_number": 1,
            "narration": "성에서 행복하게 살았던 왕자\n\n추운 겨울밤 속에서\n\n가난한 사람들을 돕고\n\n모든 보석을 나누어주고"
        },
        {
            "scene_number": 2,
            "narration": "왕자는 보석을\n\n하나씩 나누어주었습니다\n\n도시의 한복판에 서 있던 황금 왕자\n\n결국 행복을 찾았죠"
        }
    ]
    
    print("\n--- Running Validator Test ---")
    try:
        await validate_korean_readability_and_naturalness(scenes, topic="행복한 왕자", bypass_validation=False)
        print("PASS: Validator Test Passed without raising ValueError!")
    except Exception as e:
        print(f"FAIL: Validator Test Failed: {e}")
        
    print("\n--- Running Bypass Test ---")
    try:
        await validate_korean_readability_and_naturalness(scenes, topic="행복한 왕자", bypass_validation=True)
        print("PASS: Bypass Test Passed!")
    except Exception as e:
        print(f"FAIL: Bypass Test Failed: {e}")

if __name__ == "__main__":
    # Fix for windows encoding
    sys.stdout.reconfigure(encoding='utf-8')
    asyncio.run(test_validator())
