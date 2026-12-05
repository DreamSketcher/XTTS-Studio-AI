"""Resolve FFmpeg tools without installing or modifying system packages."""

import os
import shutil
import sys
from pathlib import Path


def resolve_audio_tools(base_dir, *, platform=None, search_path=None):
    """Return (ffmpeg, ffprobe, bundled_directory) for pydub.

    Windows retains the established bundled executable paths. On Unix, prefer a
    complete executable bundled pair; otherwise use the user's PATH. Resolution
    does not run a binary, download anything, or change the process PATH.
    """
    platform = sys.platform if platform is None else platform
    directory = Path(base_dir) / "ffmpeg" / "bin"
    if platform == "win32":
        return str(directory / "ffmpeg.exe"), str(directory / "ffprobe.exe"), str(directory)
    ffmpeg, ffprobe = directory / "ffmpeg", directory / "ffprobe"
    if all(p.is_file() and os.access(p, os.X_OK) for p in (ffmpeg, ffprobe)):
        return str(ffmpeg), str(ffprobe), str(directory)
    return (
        shutil.which("ffmpeg", path=search_path) or "ffmpeg",
        shutil.which("ffprobe", path=search_path) or "ffprobe",
        None,
    )


def configure_pydub(audio_segment, base_dir):
    ffmpeg, ffprobe, directory = resolve_audio_tools(base_dir)
    if directory:
        # pydub looks up ffprobe by name, so ensure it finds the same bundle.
        entries = os.environ.get("PATH", "").split(os.pathsep)
        if directory not in entries:
            os.environ["PATH"] = directory + os.pathsep + os.environ.get("PATH", "")
    audio_segment.converter = ffmpeg
    audio_segment.ffprobe = ffprobe
    return ffmpeg, ffprobe
