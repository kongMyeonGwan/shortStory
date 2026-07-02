import logging
import os
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from app.services.pipeline import jobs

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/youtube", tags=["youtube"])

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

BASE_DIR = Path(__file__).parent.parent.parent
CLIENT_SECRET_PATH = BASE_DIR / "client_secret.json"
TOKEN_PATH = BASE_DIR / "token.json"

OAUTH_STATES = {}


class YouTubeUploadRequest(BaseModel):
    job_id: str


def get_youtube_service():
    """
    Load credentials from token.json and build the YouTube service.
    Refreshes the token automatically if expired and refresh_token is present.
    Returns None if token.json is not found or invalid.
    """
    if not TOKEN_PATH.exists():
        logger.warning("token.json not found.")
        return None

    try:
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
        if not creds:
            return None

        # Check validity and refresh if expired
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                logger.info("Credentials expired. Refreshing token...")
                creds.refresh(Request())
                with open(TOKEN_PATH, "w") as f:
                    f.write(creds.to_json())
                logger.info("Saved refreshed token to token.json.")
            else:
                logger.warning("Credentials invalid and cannot be refreshed.")
                return None

        return build("youtube", "v3", credentials=creds)
    except Exception as e:
        logger.error(f"Error loading Google credentials / building service: {e}")
        return None


@router.get("/auth")
async def youtube_auth():
    """
    Starts the OAuth 2.0 flow by redirecting the user to Google.
    """
    if not CLIENT_SECRET_PATH.exists():
        raise HTTPException(
            status_code=500,
            detail=(
                "Google client_secret.json not found in backend directory. "
                "Please obtain one from Google Cloud Console."
            )
        )

    # Use flow to build the authorization URL
    flow = Flow.from_client_secrets_file(
        str(CLIENT_SECRET_PATH),
        scopes=SCOPES,
        redirect_uri="http://localhost:8000/api/youtube/callback"
    )

    auth_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent"  # Force consent screen to guarantee refresh token is returned
    )

    # Register the generated PKCE verifier for this state
    OAUTH_STATES[state] = flow.code_verifier

    return RedirectResponse(auth_url)


@router.get("/callback")
async def youtube_callback(code: str, state: str = None):
    """
    Handles Google OAuth 2.0 redirection callback.
    Exchanges code for tokens and saves token.json.
    """
    if not CLIENT_SECRET_PATH.exists():
        raise HTTPException(
            status_code=500,
            detail="Google client_secret.json not found in backend directory during callback."
        )

    try:
        flow = Flow.from_client_secrets_file(
            str(CLIENT_SECRET_PATH),
            scopes=SCOPES,
            redirect_uri="http://localhost:8000/api/youtube/callback"
        )
        
        # Restore the PKCE code verifier matching this session state
        if state and state in OAUTH_STATES:
            flow.code_verifier = OAUTH_STATES.pop(state)
            logger.info("Restored PKCE code_verifier successfully.")
        else:
            logger.warning(f"Warning: OAuth state '{state}' not found in registry.")

        flow.fetch_token(code=code)
        credentials = flow.credentials

        # Save credentials to token.json
        with open(TOKEN_PATH, "w") as f:
            f.write(credentials.to_json())

        logger.info("OAuth token successfully saved to token.json.")

        return {
            "status": "success",
            "message": "YouTube OAuth authorization successful! token.json has been created."
        }
    except Exception as e:
        logger.error(f"Error exchange authorization token: {e}")
        raise HTTPException(status_code=400, detail=f"Failed to fetch authorization token: {e}")


@router.post("/upload")
async def upload_shorts_to_youtube(req: YouTubeUploadRequest):
    """
    Upload a completed Shorts video to YouTube.
    Retrieves video_path, title, description, and hashtags from the job registry.
    """
    job_id = req.job_id

    if job_id not in jobs:
        # Reconstruct job state from disk if it exists in the output directory
        job_dir = BASE_DIR / "outputs" / job_id
        video_path = job_dir / "final_with_bgm.mp4"
        script_path = job_dir / "script.json"
        if video_path.exists() and script_path.exists():
            import json
            from app.models import Script
            from app.services.pipeline import generate_metadata_from_script
            try:
                with open(script_path, "r", encoding="utf-8") as f:
                    script_data = json.load(f)
                script_obj = Script(**script_data)
                description, hashtags = generate_metadata_from_script(script_obj)
                
                qa_path = job_dir / "subtitle_qa_report.json"
                qa_data = {}
                if qa_path.exists():
                    qa_data = json.loads(qa_path.read_text(encoding="utf-8"))

                jobs[job_id] = {
                    "status": "completed",
                    "job_id": job_id,
                    "video_path": str(video_path),
                    "final_mp4_path": str(video_path),
                    "subtitle_qa_status": qa_data.get("sheets_status"),
                    "render_status": qa_data.get("render_status"),
                    "subtitle_qa_report_path": str(qa_path) if qa_path.exists() else None,
                    "title": script_obj.title,
                    "description": description,
                    "hashtags": hashtags
                }
                logger.info(f"Successfully reconstructed job '{job_id}' from disk files.")
            except Exception as e:
                logger.error(f"Error reconstructing job {job_id} from disk: {e}")
                raise HTTPException(status_code=500, detail=f"Failed to load job from disk: {e}")
        else:
            raise HTTPException(status_code=404, detail="Job not found in memory or on disk.")

    job = jobs[job_id]
    internal_status = job.get("status", "completed") if job_id not in jobs else job.get("status", "queued")

    # The job must be completed
    if internal_status != "completed" or "video_path" not in job:
        raise HTTPException(status_code=400, detail="Shorts generation job is not completed yet.")

    subtitle_qa_status = job.get("subtitle_qa_status")
    render_status = job.get("render_status")
    if subtitle_qa_status != "subtitle_qa_passed" or render_status != "render_verified":
        raise HTTPException(
            status_code=400,
            detail=(
                "YouTube upload blocked: subtitle_qa_status must be subtitle_qa_passed "
                "and render_status must be render_verified. "
                f"Current subtitle_qa_status={subtitle_qa_status}, render_status={render_status}"
            ),
        )

    video_path = Path(job["video_path"])
    if not video_path.exists():
        raise HTTPException(status_code=404, detail=f"Video file not found at path: {video_path}")

    # Build the YouTube Data API service
    youtube = get_youtube_service()
    if not youtube:
        raise HTTPException(
            status_code=401,
            detail="YouTube authorization missing or expired. Please authenticate at: http://localhost:8000/api/youtube/auth"
        )

    # Gather metadata
    title = job.get("title", f"AI Generated Shorts - {job_id}")
    description = job.get("description", "")
    hashtags = job.get("hashtags", [])

    # Format tags for YouTube API
    # Clean the # prefix if present
    tags = [tag.lstrip("#") for tag in hashtags if tag]

    # YouTube Data API insert request body
    body = {
        "snippet": {
            "title": title[:100],  # YouTube title limit is 100 chars
            "description": description,
            "tags": tags,
            "categoryId": "22"  # 'People & Blogs' category
        },
        "status": {
            "privacyStatus": "private",  # Default to private
            "selfDeclaredMadeForKids": False
        }
    }

    try:
        logger.info(f"Starting upload for video file: {video_path}")
        media = MediaFileUpload(
            str(video_path),
            mimetype="video/mp4",
            resumable=True
        )

        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media
        )

        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.info(f"YouTube Upload Progress (Job {job_id}): {int(status.progress() * 100)}%")

        # Extract details from response
        youtube_video_id = response.get("id")
        youtube_url = f"https://youtu.be/{youtube_video_id}"

        logger.info(f"Successfully uploaded video to YouTube: {youtube_url}")

        # Update job record with YouTube upload info
        job["youtube_video_id"] = youtube_video_id
        job["youtube_url"] = youtube_url

        return {
            "status": "success",
            "youtube_video_id": youtube_video_id,
            "youtube_url": youtube_url
        }
    except Exception as e:
        logger.error(f"YouTube upload failed: {e}")
        raise HTTPException(status_code=500, detail=f"YouTube API upload failed: {e}")
