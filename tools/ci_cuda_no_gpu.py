"""Real CUDA wheel staging/rollback test on a runner that has no NVIDIA GPU.

Hardware detection is deliberately simulated *only* to reach the installer;
actual PyTorch import and the CUDA availability check are not simulated. This
is a negative test, never evidence that GPU inference works.
"""

import os
import sys
import tempfile
from pathlib import Path

from engine.env_core import cpu_gpu, torch_setup
from engine.install_lock import InstallLock
import engine.install_lock as install_lock

if not (sys.platform.startswith("linux") or sys.platform == "win32"):
    raise RuntimeError("This test requires a Linux or Windows runner")
actual_gpu = cpu_gpu.detect_gpu()
print("ACTUAL_HARDWARE", actual_gpu, flush=True)
if actual_gpu.get("vendor") == "nvidia":
    raise RuntimeError("Negative test requires a runner without NVIDIA GPU")

with tempfile.TemporaryDirectory(prefix="cuda-negative-", dir=Path.cwd()) as folder:
    root = Path(folder)
    site = root / "site-packages"
    site.mkdir()
    (site / "keep.txt").write_text("original", encoding="utf-8")
    torch_setup.SITE_PACKAGES = str(site)
    torch_setup.PORTABLE_TEMP_DIR = str(root / "temp")
    torch_setup.PORTABLE_CACHE_DIR = str(root / "cache")
    torch_setup.TORCH_CHECKPOINT_PATH = str(root / "checkpoint.json")
    torch_setup.TORCH_INSTALLED_VARIANT_PATH = str(root / "variant.json")
    install_lock.INSTALL_LOCK = InstallLock(str(root / "install.lock"))
    # Pretend the preflight succeeded solely to exercise real pip and rollback.
    torch_setup.detect_gpu = lambda: {
        "vendor": "nvidia",
        "cuda_version": "12.1",
        "compute_capability": (8, 6),
    }
    original_validate = torch_setup._validate_torch_status
    observed = []

    def validate(status, variant):
        print("ACTUAL_STAGED_TORCH_STATUS", status, flush=True)
        observed.append(status.copy())
        return original_validate(status, variant)

    torch_setup._validate_torch_status = validate
    try:
        torch_setup.install_torch(variant="cu121", progress_cb=lambda line: print(line, flush=True))
    except RuntimeError as error:
        if "CUDA не прошла проверку" not in str(error):
            raise
    else:
        raise AssertionError("CUDA install must not succeed without an actual GPU kernel")
    assert len(observed) == 1, observed
    status = observed[0]
    assert status.get("installed") and status.get("versions_match"), status
    assert status.get("cuda_runtime") == "12.1" and not status.get("cuda_available"), status
    assert (site / "keep.txt").read_text(encoding="utf-8") == "original"
    assert not (site / "torch").exists() and not (root / "variant.json").exists()
    assert not list(site.parent.glob(".xtts-torch-stage-*"))
    assert not (site.parent / ".xtts-torch-transaction.json").exists()
    print("CUDA_NO_GPU_NEGATIVE_ROLLBACK_OK; REAL_GPU_INFERENCE_NOT_TESTED", flush=True)
