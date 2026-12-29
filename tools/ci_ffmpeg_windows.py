"""Real, networked Windows smoke test of the pinned compact FFmpeg bundle."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from engine import ffmpeg_setup, install_lock

if sys.platform != "win32":
    raise RuntimeError("This test needs a Windows runner")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

with tempfile.TemporaryDirectory(prefix="xtts ffmpeg real ", dir=Path.cwd()) as root:
    root = Path(root)
    ffmpeg_setup.BIN = root / "ffmpeg" / "bin"
    ffmpeg_setup.DOWNLOADS = root / "downloads"
    install_lock.INSTALL_LOCK = install_lock.InstallLock(str(root / "install.lock"))
    print(f"Download: {ffmpeg_setup.TOTAL_SIZE} bytes, into {root}", flush=True)
    started = time.monotonic()
    ffmpeg_setup.install_ffmpeg(progress_cb=lambda line: print(line, flush=True))
    ffmpeg_setup.verify_ffmpeg(ffmpeg_setup.BIN)
    for tool in ("ffmpeg.exe", "ffprobe.exe"):
        version = subprocess.run(
            [str(ffmpeg_setup.BIN / tool), "-version"], capture_output=True, text=True, check=True
        ).stdout.splitlines()[0]
        assert "6.1.1" in version, version
        print(version, flush=True)
    assert not list(ffmpeg_setup.DOWNLOADS.glob("*.part"))
    print(f"REAL_FFMPEG_WINDOWS_OK in {time.monotonic() - started:.1f} seconds", flush=True)
