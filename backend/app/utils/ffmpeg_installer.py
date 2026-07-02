"""
FFmpeg Auto-Installer — Downloads and installs FFmpeg on Windows
so the pipeline can run without manual setup.
"""
from __future__ import annotations
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

FFMPEG_WINDOWS_URL = (
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/"
    "latest/ffmpeg-master-latest-win64-gpl.zip"
)
INSTALL_DIR = Path(os.path.expanduser("~")) / "ffmpeg"


def is_ffmpeg_installed() -> bool:
    """Check if ffmpeg is available on the system."""
    return shutil.which("ffmpeg") is not None


def install_ffmpeg_windows() -> str:
    """
    Download and install FFmpeg for Windows.
    Returns the path to the ffmpeg executable.
    """
    if platform.system() != "Windows":
        raise RuntimeError("Auto-install only supported on Windows. Install ffmpeg manually.")

    # Check if already installed in our directory
    ffmpeg_exe = INSTALL_DIR / "bin" / "ffmpeg.exe"
    if ffmpeg_exe.exists():
        _add_to_path(INSTALL_DIR / "bin")
        logger.info(f"FFmpeg already installed at {ffmpeg_exe}")
        return str(ffmpeg_exe)

    logger.info("FFmpeg not found. Downloading...")

    try:
        import httpx
    except ImportError:
        import urllib.request
        return _install_with_urllib()

    return _install_with_httpx()


def _install_with_httpx() -> str:
    """Download FFmpeg using httpx."""
    import httpx

    INSTALL_DIR.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        zip_path = Path(tmp_dir) / "ffmpeg.zip"

        logger.info(f"Downloading FFmpeg from {FFMPEG_WINDOWS_URL}...")
        with httpx.Client(follow_redirects=True, timeout=120) as client:
            with client.stream("GET", FFMPEG_WINDOWS_URL) as resp:
                resp.raise_for_status()
                with open(zip_path, "wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=8192):
                        f.write(chunk)

        logger.info(f"Downloaded FFmpeg ({zip_path.stat().st_size / 1024 / 1024:.1f} MB)")
        return _extract_and_install(zip_path)


def _install_with_urllib() -> str:
    """Download FFmpeg using urllib (no extra deps)."""
    import urllib.request

    INSTALL_DIR.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        zip_path = Path(tmp_dir) / "ffmpeg.zip"

        logger.info(f"Downloading FFmpeg from {FFMPEG_WINDOWS_URL}...")
        urllib.request.urlretrieve(FFMPEG_WINDOWS_URL, str(zip_path))

        logger.info(f"Downloaded FFmpeg ({zip_path.stat().st_size / 1024 / 1024:.1f} MB)")
        return _extract_and_install(zip_path)


def _extract_and_install(zip_path: Path) -> str:
    """Extract the FFmpeg zip and install to INSTALL_DIR."""
    with tempfile.TemporaryDirectory() as extract_dir:
        logger.info("Extracting FFmpeg...")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)

        # Find the bin directory inside the extracted folder
        extracted = Path(extract_dir)
        bin_dirs = list(extracted.rglob("bin"))
        if not bin_dirs:
            raise RuntimeError("Could not find bin directory in FFmpeg archive")

        bin_dir = bin_dirs[0]

        # Copy bin contents to install dir
        dest_bin = INSTALL_DIR / "bin"
        dest_bin.mkdir(parents=True, exist_ok=True)

        for f in bin_dir.iterdir():
            dest = dest_bin / f.name
            shutil.copy2(f, dest)
            logger.info(f"Installed: {dest}")

    _add_to_path(dest_bin)

    ffmpeg_exe = dest_bin / "ffmpeg.exe"
    # Verify installation
    result = subprocess.run([str(ffmpeg_exe), "-version"], capture_output=True, text=True)
    if result.returncode == 0:
        version_line = result.stdout.split("\n")[0]
        logger.info(f"✅ FFmpeg installed successfully: {version_line}")
    else:
        logger.warning(f"FFmpeg installed but version check failed: {result.stderr}")

    return str(ffmpeg_exe)


def _add_to_path(bin_dir: Path) -> None:
    """Add directory to PATH for the current process."""
    bin_str = str(bin_dir)
    if bin_str not in os.environ.get("PATH", ""):
        os.environ["PATH"] = bin_str + os.pathsep + os.environ.get("PATH", "")
        logger.info(f"Added {bin_str} to PATH")


def ensure_ffmpeg() -> str:
    """
    Ensure FFmpeg is available. Install if needed (Windows only).
    Returns the path to ffmpeg executable.
    """
    if is_ffmpeg_installed():
        return shutil.which("ffmpeg")

    if platform.system() == "Windows":
        return install_ffmpeg_windows()

    raise RuntimeError(
        "FFmpeg is not installed. Please install it:\n"
        "  macOS:  brew install ffmpeg\n"
        "  Ubuntu: sudo apt install ffmpeg\n"
        "  Windows: choco install ffmpeg"
    )
