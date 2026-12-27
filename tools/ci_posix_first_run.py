"""Exercise the application's staged base installer on a clean POSIX CPU runner.

This verifies the pinned dependencies and XTTS imports, but does not download
or synthesize with a model. CI resources remain in a temporary directory.
"""

import sys
import subprocess
import os
import tempfile
from pathlib import Path

from engine import first_run
from engine.install_lock import InstallLock
import engine.install_lock as install_lock

if sys.platform == "win32":
    raise SystemExit("This check requires Linux or macOS")

with tempfile.TemporaryDirectory(prefix="xtts-posix-first-", dir=Path.cwd()) as folder:
    root = Path(folder)
    first_run.TARGET = root / "python" / "xtts_env" / "Lib" / "site-packages"
    install_lock.INSTALL_LOCK = InstallLock(str(root / "environment.lock"))
    print("Installing actual staged environment to", first_run.TARGET, flush=True)
    first_run.install_first_environment(progress_cb=lambda line: print(line, flush=True))
    assert (first_run.TARGET / "TTS" / "api.py").is_file()
    print("POSIX_FIRST_RUN_CPU_OK", flush=True)
    if os.environ.get("XTTS_CI_SKIP_GUI") != "1" and (
        sys.platform.startswith("linux") or sys.platform == "darwin"
    ):
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(first_run.TARGET), str(Path.cwd())]))
        command = [sys.executable, "tools/ci_posix_gui.py"]
        if sys.platform.startswith("linux"):
            command = ["xvfb-run", "--auto-servernum", *command]
        subprocess.run(command, env=env, check=True, timeout=120)

    if os.environ.get("XTTS_CI_REAL_SYNTHESIS") == "1":
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(first_run.TARGET), str(Path.cwd())]))
        subprocess.run(
            [sys.executable, "tools/ci_posix_xtts_synthesis.py"],
            env=env,
            check=True,
            timeout=2400,
        )
