"""
FastAPI Application — Entry point for the AI Short-form Video Pipeline.
"""
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app.config import settings
from app.routers import generate, jobs, youtube

# ── Logging ───────────────────────────────────────────────────
import logging.handlers

log_formatter = logging.Formatter(
    fmt="%(asctime)s │ %(levelname)-7s │ %(name)s │ %(message)s",
    datefmt="%H:%M:%S"
)

# Console Handler
console_handler = logging.StreamHandler()
console_handler.setFormatter(log_formatter)
console_handler.setLevel(logging.INFO)

# File Handler (logs to log.txt in backend root)
file_path = Path(__file__).parent.parent / "log.txt"
file_handler = logging.FileHandler(file_path, encoding="utf-8", mode="a")
file_handler.setFormatter(log_formatter)
file_handler.setLevel(logging.INFO)

# Setup root logger
root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)
root_logger.handlers = []
root_logger.addHandler(console_handler)
root_logger.addHandler(file_handler)

# Redirect uvicorn loggers
for uvicorn_logger_name in ["uvicorn", "uvicorn.error", "uvicorn.access"]:
    u_logger = logging.getLogger(uvicorn_logger_name)
    u_logger.addHandler(file_handler)

logger = logging.getLogger(__name__)

# ── App ───────────────────────────────────────────────────────
app = FastAPI(
    title="AI Short-form Video Pipeline",
    description="주제 하나로 숏폼 영상을 자동 생성하는 AI 파이프라인",
    version="1.0.0",
)

# ── CORS ──────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ───────────────────────────────────────────────────
app.include_router(generate.router)
app.include_router(generate.shorts_router)
app.include_router(jobs.router)
app.include_router(youtube.router)

# ── Static Files (outputs) ───────────────────────────────────
output_path = Path(settings.output_dir)
output_path.mkdir(parents=True, exist_ok=True)
app.mount("/outputs", StaticFiles(directory=str(output_path)), name="outputs")


# ── Health Check ──────────────────────────────────────────────
@app.get("/")
async def root():
    return {
        "service": "AI Short-form Video Pipeline",
        "status": "running",
        "version": "1.0.0",
    }


@app.get("/health")
async def health():
    return {"status": "healthy"}


# ── Run ───────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
        reload_dirs=["app"],
    )
