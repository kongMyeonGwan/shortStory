import asyncio
import sys
from unittest.mock import AsyncMock, MagicMock

# Setup path
sys.path.insert(0, 'app')

import app.services.script_generator as sg

async def run_test():
    # Mock OpenAI client
    sg.client = MagicMock()
    mock_create = AsyncMock()
    sg.client.chat.completions.create = mock_create
    
    # Mock response
    mock_choice = MagicMock()
    mock_choice.message.content = '''{
  "title": "테스트",
  "character_sheet": "테스트 캐릭터",
  "scenes": [
    {
      "scene_number": 1,
      "narration": "첫 번째 장면 나레이션",
      "image_prompt": "첫 번째 이미지 프롬프트",
      "visual_tone": "neutral"
    }
  ]
}'''
    mock_response = MagicMock()
    mock_response.choices = [mock_choice]
    mock_create.return_value = mock_response

    print("--- Test 1: duration_seconds = 60 ---")
    try:
        # We expect validation to fail because the mock returns 1 scene instead of 15,
        # but it will print the log line "[attempt 1] Generating script: ... scenes=XX"
        await sg.generate_script(topic="test topic", duration_seconds=60, max_retries=0)
    except Exception as e:
        print("Expected error:", e)

if __name__ == '__main__':
    asyncio.run(run_test())
