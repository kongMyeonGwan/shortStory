import requests
import json
import time
import re

url = "http://localhost:8000/api/generate/stream"
payload = {
    "topic": "행복한 왕자",
    "language": "ko",
    "duration_seconds": 60,
    "voice_id": "pNInz6obpgDQGcFmaJgB",
    "bgm_name": "moonlight",
    "visual_style": "pixar"
}

print("Starting Happy Prince 60s generation...")
response = requests.post(url, json=payload, stream=True)

qa_results = {
    "Story Continuity QA": "PENDING",
    "Story Density QA": "PENDING",
    "Repetition QA": "PENDING",
    "Image Vision QA": "PENDING",
    "Image Story Alignment QA": "PENDING",
    "Final Story QA": "PENDING",
    "Final Cinematic Score": "PENDING",
    "Final MP4": "PENDING"
}

for line in response.iter_lines(decode_unicode=True):
    if line:
        if line.startswith("data: "):
            data_str = line[6:]
            try:
                data = json.loads(data_str)
            except:
                continue
        else:
            continue

        step = data.get("step", "")
        msg = data.get("msg", "")
        progress = data.get("progress", 0)

        # Check for QA results in message
        msg_upper = msg.upper()

        if "STORY CONTINUITY" in msg_upper:
            qa_results["Story Continuity QA"] = "PASS" if "PASS" in msg_upper else "FAIL"
        if "STORY DENSITY" in msg_upper:
            qa_results["Story Density QA"] = "PASS" if "PASS" in msg_upper else "FAIL"
        if "REPETITION" in msg_upper:
            qa_results["Repetition QA"] = "PASS" if "PASS" in msg_upper else "FAIL"
        if "IMAGE VISION" in msg_upper:
            qa_results["Image Vision QA"] = "PASS" if "PASS" in msg_upper else "FAIL"
        if "IMAGE STORY ALIGNMENT" in msg_upper:
            qa_results["Image Story Alignment QA"] = "PASS" if "PASS" in msg_upper else "FAIL"
        if "FINAL STORY" in msg_upper:
            qa_results["Final Story QA"] = "PASS" if "PASS" in msg_upper else "FAIL"
        if "CINEMATIC SCORE" in msg_upper:
            qa_results["Final Cinematic Score"] = "PASS" if "PASS" in msg_upper else "FAIL"
        if "completed" in step:
            result_url = data.get("result_url", "")
            qa_results["Final MP4"] = "PASS" if result_url else "FAIL"

        # Print progress
        if progress > 0:
            print(f"Progress: {progress}% - {msg[:100]}...")

        # Print final results
        if step == "completed":
            print("\n" + "="*50)
            print("FINAL RESULTS")
            print("="*50)
            for key, value in qa_results.items():
                print(f"{key}: {value}")
            print("="*50)
            break
