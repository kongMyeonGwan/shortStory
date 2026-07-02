"""
Jobs Router — Job status queries and video file downloads.
"""
import logging
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from app.services.pipeline import jobs

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("/{job_id}")
async def get_job_status(job_id: str):
    """Get the current status of a video generation job mapped to n8n format."""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")

    job = jobs[job_id]
    internal_status = job.get("status", "queued")

    # Map internal status to: pending / processing / completed / failed
    if internal_status in ("queued", "pending"):
        status = "pending"
    elif internal_status == "completed":
        status = "completed"
    elif internal_status == "failed":
        status = "failed"
    else:
        status = "processing"

    progress = job.get("progress", 0.0)
    # Ensure completed jobs have 100% progress
    if status == "completed":
        progress = 100.0

    download_url = job.get("download_url") or job.get("result_url") or f"/api/jobs/{job_id}/download"
    response_data = {
        "job_id": job_id,
        "status": status,
        "subtitle_qa_status": job.get("subtitle_qa_status"),
        "render_status": job.get("render_status"),
        "download_url": download_url if status == "completed" else None,
        "final_mp4_path": job.get("final_mp4_path") or job.get("video_path"),
        "subtitle_qa_report_path": job.get("subtitle_qa_report_path"),
        "progress": progress,
        "error": job.get("error"),
    }

    if status == "completed":
        # Return video_url, title, description, and hashtags when completed
        response_data["video_url"] = job.get("result_url")
        response_data["title"] = job.get("title", "")
        response_data["description"] = job.get("description", "")
        response_data["hashtags"] = job.get("hashtags", [])

    return response_data


@router.get("/{job_id}/download")
async def download_video(job_id: str):
    """Download the completed video file."""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")

    job = jobs[job_id]

    if "video_path" not in job:
        raise HTTPException(status_code=400, detail="Video not yet ready")

    video_path = Path(job["video_path"])
    if not video_path.exists():
        raise HTTPException(status_code=404, detail="Video file not found")

    return FileResponse(
        path=str(video_path),
        media_type="video/mp4",
        filename=f"shortform_{job_id}.mp4",
    )
