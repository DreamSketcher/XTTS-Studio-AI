"""Real Linux NVIDIA test in a disposable checkout; refuses CPU fallback.

Run only on a trusted, dedicated or ephemeral GPU Actions runner. Uses the
application's first-run and CUDA installers and tests XTTS and isolated RVC.
The workflow creates and removes a fresh source archive around this script.
"""

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from engine import first_run
from engine.env_core import cpu_gpu, torch_setup

if os.environ.get("XTTS_CI_GPU_WORKSPACE") != "1":
    raise RuntimeError("Only run in the dedicated disposable GPU CI checkout")
if sys.platform != "linux" or platform.machine() != "x86_64":
    raise RuntimeError("This test requires Linux x86_64")
if (Path.cwd() / "python").exists():
    raise RuntimeError("Refusing to overwrite an existing application environment")
for tool in ("nvidia-smi", "ffmpeg"):
    if not shutil.which(tool):
        raise RuntimeError(f"Required tool is missing: {tool}")
if not (shutil.which("espeak-ng") or shutil.which("espeak")):
    raise RuntimeError("espeak or espeak-ng is required to generate a synthetic reference")

subprocess.run(["nvidia-smi"], check=True, timeout=30)
gpu = cpu_gpu.detect_gpu()
print("REAL_NVIDIA_HARDWARE", gpu, flush=True)
assert gpu.get("vendor") == "nvidia", gpu
cap = gpu.get("compute_capability")
assert cap and tuple(cap) < (10, 0), gpu
driver_cuda = torch_setup._parse_cuda_version(gpu.get("cuda_version"))
assert driver_cuda and driver_cuda >= (12, 1), gpu

# Exactly the application's install paths in a disposable copy, never the
# runner's own Python environment or the original repository checkout.
first_run.install_first_environment(progress_cb=lambda line: print(line, flush=True))
assert first_run.TARGET.is_dir()
status = torch_setup.install_torch(
    variant="cu121", progress_cb=lambda line: print(line, flush=True)
)
torch_setup._validate_torch_status(status, "cu121")
print("REAL_CUDA_INSTALL_AND_KERNEL_OK", status, flush=True)

env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(first_run.TARGET), str(Path.cwd())]))
env["XTTS_CI_DEVICE"] = "cuda"
subprocess.run(
    [sys.executable, "tools/ci_posix_xtts_synthesis.py"], env=env, check=True, timeout=2400
)

env["XTTS_CI_RVC_DEVICE"] = "cuda:0"
subprocess.run(
    [sys.executable, "tools/ci_rvc_isolated_windows.py"], env=env, check=True, timeout=2400
)
print("REAL_LINUX_NVIDIA_XTTS_AND_ISOLATED_RVC_OK", flush=True)
