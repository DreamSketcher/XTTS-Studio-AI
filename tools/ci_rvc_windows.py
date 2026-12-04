"""Real Windows test: install the pinned base environment, then install RVC into a staged copy."""

import sys
import os
import subprocess
import tempfile
import threading
from pathlib import Path

from engine import first_run
from engine.env_core import rvc_setup, torch_setup
from engine.install_lock import InstallLock
import engine.install_lock as install_lock

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

with tempfile.TemporaryDirectory(prefix="xtts rvc test ", dir=Path.cwd()) as directory:
    root = Path(directory)
    target = root / "python" / "xtts_env" / "Lib" / "site-packages"
    first_run.TARGET = target
    rvc_setup.SITE_PACKAGES = str(target)
    torch_setup.SITE_PACKAGES = str(target)
    rvc_setup.PORTABLE_TEMP_DIR = str(root / "temp")
    rvc_setup.PORTABLE_CACHE_DIR = str(root / "pip_cache")
    install_lock.INSTALL_LOCK = InstallLock(str(root / "environment.lock"))

    def progress(line):
        print(line, flush=True)

    print("Installing real pinned base environment", flush=True)
    first_run.install_first_environment(progress_cb=progress)
    print("Installing optional RVC into staged environment", flush=True)
    rvc_setup.install_rvc(progress_cb=progress, cancel_event=threading.Event())
    status = rvc_setup.rvc_status(str(target))
    assert status.get("installed"), status
    assert torch_setup.torch_status(str(target)).get("installed")
    print("REAL_RVC_IMPORT_WINDOWS_OK", flush=True)
    # Download the real pinned weights through the same app path (no implicit
    # upstream downloader), then run an actual CPU conversion in a cold process.
    from engine import rvc_assets

    rvc_assets.prepare_assets(
        target / "rvc_python", progress_cb=lambda event: print(event, flush=True)
    )
    env = dict(
        os.environ, PYTHONPATH=os.pathsep.join([str(target), str(Path.cwd())]), PYTHONUTF8="1"
    )
    subprocess.run([sys.executable, "tools/ci_rvc_inference.py"], env=env, check=True, timeout=900)
    print("REAL_RVC_ASSETS_AND_INFERENCE_WINDOWS_OK", flush=True)
