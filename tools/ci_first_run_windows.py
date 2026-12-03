"""Networked Windows regression: build the real pinned environment, no model download."""

import tempfile
import sys
from pathlib import Path

from engine import first_run
from engine.install_lock import InstallLock
import engine.install_lock as install_lock

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

with tempfile.TemporaryDirectory(prefix="xtts first run ", dir=Path.cwd()) as directory:
    directory = Path(directory)
    first_run.TARGET = directory / "python" / "xtts_env" / "Lib" / "site-packages"
    install_lock.INSTALL_LOCK = InstallLock(str(directory / "environment.lock"))
    print("Testing the actual pinned first-run installation into", first_run.TARGET, flush=True)
    first_run.install_first_environment(progress_cb=lambda line: print(line, flush=True))
    assert (first_run.TARGET / "TTS" / "api.py").is_file()
    assert not list((first_run.TARGET / "TTS").rglob("*.pyd"))
    print("REAL_FIRST_RUN_WINDOWS_OK", flush=True)
