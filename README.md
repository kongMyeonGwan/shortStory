# AI 숏폼 영상 자동화 파이프라인

주제 하나만 입력하면 **대본 → 이미지 → 나레이션 → 자막 → 최종 MP4** 까지 자동 생성하는 AI 파이프라인.

## 🛠 Tech Stack

| Layer | Technology |
|:---|:---|
| Backend | Python 3.12 + FastAPI |
| Frontend | React 18 + TypeScript + Vite |
| Script | OpenAI GPT-4o |
| Images | OpenAI GPT Image (gpt-image-1) |
| TTS | ElevenLabs API |
| Video | FFmpeg |

## 🚀 Quick Start

### 1. Prerequisites

- Python 3.10+
- Node.js 18+
- FFmpeg (`choco install ffmpeg` or manual install)
- OpenAI API Key
- ElevenLabs API Key

### 2. Backend Setup

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate  # Windows
pip install -r requirements.txt

# Copy and fill in your API keys
cp .env.example .env
# Edit .env with your keys

# Start server
python -m uvicorn app.main:app --reload --port 8000
```

### 3. Frontend Setup

```bash
cd frontend
npm install
npm run dev  # Starts on http://localhost:3000
```

### 4. Open Browser

Navigate to `http://localhost:3000` and enter a topic!

## 📁 Project Structure

```
backend/
  app/
    main.py              # FastAPI entry point
    config.py            # Environment config
    models.py            # Pydantic schemas
    routers/             # API endpoints
    services/            # Core pipeline services
      script_generator   # GPT-4o script generation
      image_generator    # Image generation
      tts_generator      # ElevenLabs TTS
      video_composer     # FFmpeg video assembly
      pipeline           # Orchestrator
    utils/
      ffmpeg_helpers     # FFmpeg command builders

frontend/
  src/
    components/          # React UI components
    hooks/               # Custom hooks (SSE)
    types/               # TypeScript types
```
