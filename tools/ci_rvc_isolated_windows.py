"""Real isolated RVC setup and conversion on Windows; does not install XTTS."""

import os
import sys
import threading
import subprocess
from pathlib import Path

from engine import rvc_environment, rvc_assets
from engine.rvc_isolated_install import install_isolated, isolated_status

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

install_isolated(progress_cb=lambda line: print(line, flush=True), cancel_event=threading.Event())
status = isolated_status()
assert status["installed"], status
if os.environ.get("XTTS_CI_RVC_DEVICE") == "cuda:0":
    from engine.env_core.torch_setup import torch_status, _validate_torch_status

    gpu_status = torch_status(str(rvc_environment.RVC_SITE))
    _validate_torch_status(gpu_status, "cu121")
    print("ISOLATED_RVC_CUDA_KERNEL_OK", gpu_status, flush=True)
rvc_assets.prepare_assets(
    rvc_environment.RVC_ASSETS, progress_cb=lambda event: print(event, flush=True)
)
script = (
    rvc_environment.ISOLATION_BOOTSTRAP
    + "import runpy; sys.path.insert(0,sys.argv[1]); sys.path.insert(1,sys.argv[2]); "
    "import engine.rvc_environment as e; e.mode=lambda: 'isolated'; e.is_worker=lambda: False; "
    "import engine.diagnostics as d; d.enabled=lambda: True; "
    "runpy.run_path(sys.argv[3],run_name='__main__')"
)
cmd = [
    sys.executable,
    "-I",
    "-S",
    "-c",
    script,
    str(rvc_environment.RVC_SITE),
    str(Path.cwd()),
    str(Path.cwd() / "tools" / "ci_rvc_inference.py"),
]
subprocess.run(cmd, env=rvc_environment.worker_env(), check=True, timeout=1200)
print("ISOLATED_RVC_REAL_CONVERSION_OK", flush=True)
