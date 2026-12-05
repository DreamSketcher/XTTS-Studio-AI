"""Safety checks for the real-GPU test harness, no GPU or network required."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "ci_linux_cuda_real.py"


def run_harness(tmp_path, **extra_env):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1", **extra_env)
    return subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=tmp_path, env=env, capture_output=True, text=True
    )


def test_real_gpu_harness_requires_explicit_disposable_workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("XTTS_CI_GPU_WORKSPACE", raising=False)
    result = run_harness(tmp_path)
    assert result.returncode != 0
    assert "dedicated disposable GPU CI checkout" in result.stderr
    assert not (tmp_path / "python").exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux-specific GPU harness")
def test_real_gpu_harness_preserves_existing_environment(tmp_path):
    environment = tmp_path / "python"
    environment.mkdir()
    marker = environment / "keep.txt"
    marker.write_text("existing user data", encoding="utf-8")
    result = run_harness(tmp_path, XTTS_CI_GPU_WORKSPACE="1")
    assert result.returncode != 0
    assert "Refusing to overwrite an existing application environment" in result.stderr
    assert marker.read_text(encoding="utf-8") == "existing user data"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux-specific GPU harness")
def test_real_gpu_harness_fails_closed_without_nvidia_smi(tmp_path):
    result = run_harness(tmp_path, XTTS_CI_GPU_WORKSPACE="1", PATH="")
    assert result.returncode != 0
    assert "Required tool is missing: nvidia-smi" in result.stderr
    assert not (tmp_path / "python").exists()
