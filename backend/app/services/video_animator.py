"""
Video Animator — turns a single still scene image into a short moving clip
(image-to-video) using Seedance 2.0 via fal.ai.

Used by the shortform SEMI-AUTO (manual) mode: after images are generated the user
picks which scenes to animate; only those images are sent here.

Resilience: if no FAL_KEY is configured (or USE_MOCK_APIS is on), we fall back to a
LOCAL MOCK clip — a strong ffmpeg push-in on the still — so the whole manual flow
(pause → select → resume → render) is testable at zero cost before a key exists.
"""
from __future__ import annotations
import asyncio
import base64
import logging
import subprocess
from pathlib import Path
from typing import Optional

import httpx

from app.config import settings
from app.utils.ffmpeg_helpers import get_ffmpeg_path

logger = logging.getLogger(__name__)

_FAL_QUEUE_BASE = "https://queue.fal.run"


def build_motion_prompt(narration: str = "", image_prompt: str = "") -> str:
    """Auto-derive a gentle, safe motion prompt for a scene.

    Kept deliberately conservative: subtle, natural, cinematic motion that animates
    the existing frame without inventing new content or distorting faces. The user
    can override this per-scene in the manual UI.
    """
    hint = (narration or image_prompt or "").strip().replace("\n", " ")
    base = (
        "Subtle, natural, cinematic motion that brings this still image to life: "
        "gentle camera push-in, soft parallax, and small lifelike movement "
        "(hair, cloth, breathing, ambient light). Keep the character's identity, "
        "face, age, and composition unchanged. No new objects, no text, no morphing."
    )
    if hint:
        base += f" Scene context: {hint[:200]}"
    return base


def _seedance_aspect_ratio(width: int, height: int) -> str:
    """Map render dims to the nearest Seedance aspect_ratio enum."""
    if height > width:
        return "9:16"
    if width > height:
        return "16:9"
    return "1:1"


async def _generate_mock_clip(
    image_path: Path,
    output_path: Path,
    duration: int,
    width: int,
    height: int,
) -> Path:
    """Zero-cost stand-in for real image-to-video: a strong push-in on the still.

    This is intentionally more pronounced than the normal Ken Burns so the animated
    scene is visibly distinct in a test render even without a fal key.
    """
    ffmpeg = get_ffmpeg_path()
    fps = 30
    total_frames = int(duration * fps)
    # Strong, steady push-in (zoom 1.0 → ~1.4) so the mock clearly "moves".
    zoompan = (
        f"zoompan=z='min(zoom+0.0025,1.4)':d={total_frames}"
        f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
    )
    filter_complex = f"[0:v]scale={width * 3}:{height * 3}:flags=lanczos,{zoompan},format=yuv420p[v]"
    cmd = [
        ffmpeg, "-y",
        "-loop", "1",
        "-i", str(image_path),
        "-filter_complex", filter_complex,
        "-map", "[v]",
        "-t", str(duration),
        "-r", str(fps),
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        str(output_path),
    ]

    def _run():
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    res = await asyncio.to_thread(_run)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace")[-300:]
        raise RuntimeError(f"Mock animation clip failed: {err}")
    logger.info("[MOCK i2v] generated push-in clip → %s (%ds)", output_path, duration)
    return output_path


async def _call_seedance(
    image_path: Path,
    motion_prompt: str,
    duration: int,
    aspect_ratio: str,
    output_path: Path,
) -> Path:
    """Real Seedance 2.0 image-to-video via the fal.ai queue API."""
    img_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    data_uri = f"data:image/png;base64,{img_b64}"
    payload = {
        "image_url": data_uri,
        "prompt": motion_prompt,
        "resolution": settings.seedance_resolution,
        "duration": str(duration),
        "aspect_ratio": aspect_ratio,
        "generate_audio": False,  # we mux our own TTS narration
    }
    headers = {"Authorization": f"Key {settings.fal_key}", "Content-Type": "application/json"}
    model = settings.seedance_model
    submit_url = f"{_FAL_QUEUE_BASE}/{model}"

    async with httpx.AsyncClient(timeout=60.0) as client:
        submit = await client.post(submit_url, json=payload, headers=headers)
        submit.raise_for_status()
        req = submit.json()
        request_id = req["request_id"]
        logger.info("Seedance submitted request_id=%s (dur=%ss ar=%s)", request_id, duration, aspect_ratio)

        status_url = f"{_FAL_QUEUE_BASE}/{model}/requests/{request_id}/status"
        result_url = f"{_FAL_QUEUE_BASE}/{model}/requests/{request_id}"

        # Poll up to ~6 minutes (video gen is slow).
        for attempt in range(120):
            await asyncio.sleep(3.0)
            st = await client.get(status_url, headers=headers)
            st.raise_for_status()
            status = st.json().get("status")
            if status == "COMPLETED":
                break
            if status in ("FAILED", "ERROR", "CANCELLED"):
                raise RuntimeError(f"Seedance job {status}: {st.text[:300]}")
        else:
            raise RuntimeError("Seedance job timed out after polling")

        res = await client.get(result_url, headers=headers)
        res.raise_for_status()
        video = res.json().get("video") or {}
        video_url = video.get("url")
        if not video_url:
            raise RuntimeError(f"Seedance result had no video url: {res.text[:300]}")

        dl = await client.get(video_url)
        dl.raise_for_status()
        output_path.write_bytes(dl.content)

    logger.info("Seedance clip saved → %s (%d bytes)", output_path, output_path.stat().st_size)
    return output_path


async def animate_image_seedance(
    image_path: Path,
    output_path: Path,
    motion_prompt: str,
    duration: Optional[int] = None,
    width: int = 1080,
    height: int = 1920,
) -> Path:
    """Animate one still image into a short clip.

    Falls back to a local mock clip when no fal key is configured or in mock mode,
    so the manual flow works end-to-end without paying for / configuring Seedance.
    """
    duration = int(duration or settings.i2v_clip_seconds)
    duration = max(4, min(15, duration))  # Seedance supports 4-15s
    output_path.parent.mkdir(parents=True, exist_ok=True)

    use_mock = settings.use_mock_apis or not settings.fal_key
    if use_mock:
        reason = "USE_MOCK_APIS" if settings.use_mock_apis else "no FAL_KEY"
        logger.info("Animating scene image via MOCK clip (%s): %s", reason, image_path.name)
        return await _generate_mock_clip(image_path, output_path, duration, width, height)

    aspect_ratio = _seedance_aspect_ratio(width, height)
    try:
        return await _call_seedance(image_path, motion_prompt, duration, aspect_ratio, output_path)
    except Exception as e:
        logger.error("Seedance animation failed for %s (%s) — falling back to mock clip", image_path.name, e)
        return await _generate_mock_clip(image_path, output_path, duration, width, height)
