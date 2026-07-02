import asyncio
import httpx
import sys

async def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        
    url = "http://localhost:8000/api/generate/background"
    payload = {
        "topic": "우동 한 그릇",
        "language": "ko",
        "duration_seconds": 60,
        "bgm_name": "moonlight",
        "visual_style": "pixar",
        "voice_speed_factor": 1.0
    }
    
    print("1. Sending background generate request...")
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(url, json=payload)
        data = response.json()
        print("Response:", data)
        
        job_id = data["job_id"]
        poll_url = f"http://localhost:8000{data['poll_url']}"
        
        print(f"\n2. Polling status for job: {job_id} at {poll_url}")
        for i in range(120):  # poll up to 10 minutes
            await asyncio.sleep(5)
            status_resp = await client.get(poll_url)
            status_data = status_resp.json()
            status = status_data.get("status")
            progress = status_data.get("progress", 0.0)
            message = status_data.get("message", "")
            print(f"[{i*5}s] Status: {status} | Progress: {progress}% | Msg: {message}")
            
            if status == "completed":
                print("\n🎉 Generation completed successfully!")
                print("Result:", status_data)
                break
            elif status == "failed":
                print("\n❌ Generation failed!")
                print("Error:", status_data.get("error"))
                break

if __name__ == "__main__":
    asyncio.run(main())
