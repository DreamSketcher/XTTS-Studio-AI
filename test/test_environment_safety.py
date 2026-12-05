import json
import subprocess
from unittest.mock import MagicMock

import pytest

from engine.env_core import cpu_gpu, diagnostics, torch_setup as ts


def test_gpu_preference_does_not_override_hardware(monkeypatch):
    monkeypatch.setattr(
        "engine.settings_store.load_settings", lambda: {"torch_device_preference": "gpu"}
    )
    for gpu in (
        {"vendor": "amd"},
        {"vendor": "nvidia", "cuda_version": None},
        {"vendor": "nvidia", "cuda_version": "11.8"},
    ):
        assert ts._pick_torch_variant(gpu)[0] == "cpu"


def test_structured_gpu_query_and_multi_gpu(monkeypatch):
    def run(args, **kwargs):
        if len(args) == 1:
            return MagicMock(returncode=0, stdout="CUDA Version: 12.8 |")
        if "compute_cap" in args[1]:
            return MagicMock(
                returncode=0,
                stdout="NVIDIA H100, 81920, 570.1, 9.0\nNVIDIA RTX 5090, 32768, 570.1, 12.0\n",
            )
        return MagicMock(returncode=0, stdout="81920\n")

    monkeypatch.setattr(subprocess, "run", run)
    gpu = cpu_gpu.detect_gpu()
    assert gpu["name"] == "NVIDIA H100"
    assert gpu["compute_capability"] == (9, 0)
    assert len(gpu["devices"]) == 2


def test_wmi_prefers_nvidia_even_when_intel_first(monkeypatch):
    def run(args, **kwargs):
        if args[0] == "nvidia-smi":
            raise FileNotFoundError()
        return MagicMock(returncode=0, stdout="Intel UHD\nNVIDIA RTX 3060\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert cpu_gpu.detect_gpu()["vendor"] == "nvidia"
    assert cpu_gpu.detect_gpu()["cuda_version"] is None


def test_cpu_detection_never_runs_pip(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "cpuinfo", None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("unexpected subprocess"))
    assert not cpu_gpu._ensure_cpuinfo()


def test_recovery_recognizes_cu121(tmp_path, monkeypatch):
    dist = tmp_path / "torch-2.2.2+cu121.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Name: torch\nVersion: 2.2.2+cu121\n")
    monkeypatch.setattr(diagnostics, "SITE_PACKAGES", str(tmp_path))
    assert diagnostics._detect_installed_torch_suffix() == "cu121"
    assert diagnostics._resolve_recovery_torch_variant()[0] == "cu121"


def test_probe_uses_argument_not_interpolated_path(monkeypatch):
    target = "a'b\\site"
    monkeypatch.setattr(ts, "SITE_PACKAGES", target)

    def run(args, **kwargs):
        assert args[-1] == target
        assert target not in args[-2]
        data = {
            "installed": True,
            "version": "2.2.2+cu121",
            "cuda_available": True,
            "cuda_kernel_ok": False,
            "cuda_error": "no kernel image",
        }
        return MagicMock(returncode=0, stdout="TORCH_STATUS=" + json.dumps(data))

    monkeypatch.setattr(ts.subprocess, "run", run)
    assert ts.torch_status()["cuda_kernel_ok"] is False


def configure_install(monkeypatch, tmp_path):
    monkeypatch.setattr(ts, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(ts, "SITE_PACKAGES", str(tmp_path / "site"))
    monkeypatch.setattr(ts, "PORTABLE_TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(ts, "PORTABLE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(ts, "TORCH_CHECKPOINT_PATH", str(tmp_path / "checkpoint"))
    monkeypatch.setattr(ts, "TORCH_INSTALLED_VARIANT_PATH", str(tmp_path / "variant"))


def test_blackwell_blocked_before_modifications(monkeypatch, tmp_path):
    configure_install(monkeypatch, tmp_path)
    monkeypatch.setattr(
        ts,
        "detect_gpu",
        lambda: {"vendor": "nvidia", "cuda_version": "12.8", "compute_capability": (12, 0)},
    )
    monkeypatch.setattr(ts.subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected pip"))
    with pytest.raises(RuntimeError, match="слишком новый"):
        ts.install_torch(variant="cu121")
    assert not ts._install_guard.locked()


def test_failed_download_does_not_clean_or_fallback(monkeypatch, tmp_path):
    configure_install(monkeypatch, tmp_path)
    monkeypatch.setattr(
        ts,
        "detect_gpu",
        lambda: {"vendor": "nvidia", "cuda_version": "12.1", "compute_capability": (8, 6)},
    )
    site = tmp_path / "site"
    site.mkdir()
    (site / "keep").write_text("safe")
    commands = []

    def popen(cmd, **kwargs):
        commands.append(cmd)
        return MagicMock(returncode=1)

    monkeypatch.setattr(ts.subprocess, "Popen", popen)
    monkeypatch.setattr(diagnostics, "_read_pip_output", lambda *args: None)
    with pytest.raises(RuntimeError, match="pip"):
        ts.install_torch(variant="cu121")
    assert (site / "keep").read_text() == "safe"
    assert len(commands) == 1 and "download" in commands[0]
    assert not ts._install_guard.locked()


def test_success_checks_kernel_and_installs_dependencies(monkeypatch, tmp_path):
    configure_install(monkeypatch, tmp_path)
    monkeypatch.setattr(
        ts,
        "detect_gpu",
        lambda: {"vendor": "nvidia", "cuda_version": "12.1", "compute_capability": (8, 6)},
    )
    cmds = []
    monkeypatch.setattr(
        ts.subprocess, "Popen", lambda cmd, **kwargs: (cmds.append(cmd) or MagicMock(returncode=0))
    )
    monkeypatch.setattr(diagnostics, "_read_pip_output", lambda *args: None)
    monkeypatch.setattr(
        ts,
        "torch_status",
        lambda *args: {
            "installed": True,
            "version": "2.2.2+cu121",
            "torchaudio_version": "2.2.2+cu121",
            "torchvision_version": "0.17.2+cu121",
            "cuda_runtime": "12.1",
            "cuda_available": True,
            "cuda_kernel_ok": False,
        },
    )
    with pytest.raises(RuntimeError, match="CUDA не прошла"):
        ts.install_torch(variant="cu121")
    assert len(cmds) == 2
    assert "download" in cmds[0] and "--no-index" in cmds[1]
    assert "--no-deps" not in cmds[0] and "--no-deps" not in cmds[1]
    assert not (tmp_path / "variant").exists()


def test_cancel_during_download_does_not_fallback(monkeypatch, tmp_path):
    configure_install(monkeypatch, tmp_path)
    monkeypatch.setattr(
        ts,
        "detect_gpu",
        lambda: {"vendor": "nvidia", "cuda_version": "12.1", "compute_capability": (8, 6)},
    )
    cmds = []
    proc = MagicMock(returncode=-15)
    monkeypatch.setattr(ts.subprocess, "Popen", lambda cmd, **kwargs: (cmds.append(cmd) or proc))

    def cancel(proc, callback):
        assert ts.cancel_install_torch()

    monkeypatch.setattr(diagnostics, "_read_pip_output", cancel)
    with pytest.raises(RuntimeError, match="отменена"):
        ts.install_torch(variant="cu121")
    assert len(cmds) == 1 and "download" in cmds[0]
    proc.terminate.assert_called_once()
    assert not ts._install_guard.locked()


def test_cpu_install_success_records_validated_variant(monkeypatch, tmp_path):
    configure_install(monkeypatch, tmp_path)
    monkeypatch.setattr(ts, "detect_gpu", lambda: {"vendor": "unknown"})
    monkeypatch.setattr(ts.subprocess, "Popen", lambda *a, **k: MagicMock(returncode=0))
    monkeypatch.setattr(diagnostics, "_read_pip_output", lambda *a: None)
    monkeypatch.setattr(
        ts,
        "torch_status",
        lambda *args: {
            "installed": True,
            "version": "2.2.2+cpu",
            "torchaudio_version": "2.2.2+cpu",
            "torchvision_version": "0.17.2+cpu",
            "cuda_runtime": None,
        },
    )
    ts.install_torch(variant="cpu")
    assert json.loads((tmp_path / "variant").read_text())["variant"] == "cpu"
    assert not (tmp_path / "checkpoint").exists()


def test_cpu_device_preference_is_respected(monkeypatch):
    # Load this lightweight module in isolation instead of importing all TTS backends.
    import importlib.util
    import sys
    import types
    from pathlib import Path

    fake_torch = types.ModuleType("torch")
    fake_torch.cuda = types.SimpleNamespace(is_available=lambda: True)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    spec = importlib.util.spec_from_file_location(
        "test_tts_device", Path(__file__).resolve().parents[1] / "engine/tts/device.py"
    )
    device = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(device)

    monkeypatch.setattr(device.torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(
        "engine.settings_store.load_settings", lambda: {"torch_device_preference": "cpu"}
    )
    assert device.detect_device() == "cpu"
    monkeypatch.setattr(
        "engine.settings_store.load_settings", lambda: {"torch_device_preference": "gpu"}
    )
    assert device.detect_device() == "cuda"


def test_recovery_repairs_whole_torch_family_once(monkeypatch, tmp_path):
    cache = {"deleted_files": [{"package": "torchaudio"}, {"package": "torchvision"}]}
    saved = []
    monkeypatch.setattr(diagnostics, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(diagnostics, "_clean_dataclasses_backport", lambda: [])
    monkeypatch.setattr(diagnostics, "load_safe_files_cache", lambda: cache)
    monkeypatch.setattr(
        diagnostics, "save_safe_files_cache", lambda value: saved.append(value.copy())
    )
    monkeypatch.setattr(diagnostics, "clear_diagnostics_cache", lambda: None)
    monkeypatch.setattr(diagnostics, "parse_requirements_txt", lambda: {})
    monkeypatch.setattr(diagnostics, "run_full_diagnostics", lambda **kwargs: {})
    monkeypatch.setattr(diagnostics, "_resolve_recovery_torch_variant", lambda: ("cu121", "index"))
    calls = []
    monkeypatch.setattr(ts, "install_torch", lambda **kwargs: calls.append(kwargs))
    result = diagnostics.run_error_recovery()
    assert len(calls) == 1 and calls[0]["variant"] == "cu121"
    assert result and saved[-1]["deleted_files"] == []


def test_failed_post_promotion_verification_rolls_back(monkeypatch, tmp_path):
    configure_install(monkeypatch, tmp_path)
    site = tmp_path / "site"
    site.mkdir()
    (site / "torch").mkdir()
    (site / "torch" / "old.txt").write_text("old torch")
    (site / "other.txt").write_text("original")
    monkeypatch.setattr(ts, "detect_gpu", lambda: {"vendor": "unknown"})

    def pip(cmd, **kwargs):
        if "install" in cmd:
            stage = __import__("pathlib").Path(cmd[cmd.index("--target") + 1])
            assert stage != site
            (stage / "new.txt").write_text("candidate")
        return MagicMock(returncode=0)

    monkeypatch.setattr(ts.subprocess, "Popen", pip)
    monkeypatch.setattr(diagnostics, "_read_pip_output", lambda *args: None)
    valid = {
        "installed": True,
        "version": "2.2.2+cpu",
        "torchaudio_version": "2.2.2+cpu",
        "torchvision_version": "0.17.2+cpu",
        "cuda_runtime": None,
    }
    states = iter([valid, {"installed": False, "error": "broken after rename"}])
    monkeypatch.setattr(ts, "torch_status", lambda *args: next(states))
    with pytest.raises(RuntimeError, match="не прошла"):
        ts.install_torch(variant="cpu")
    assert (site / "torch" / "old.txt").read_text() == "old torch"
    assert (site / "other.txt").read_text() == "original"
    assert not (site / "new.txt").exists()
    assert not (tmp_path / ".xtts-torch-transaction.json").exists()


def test_failed_pip_in_stage_does_not_modify_existing_environment(monkeypatch, tmp_path):
    configure_install(monkeypatch, tmp_path)
    site = tmp_path / "site"
    site.mkdir()
    (site / "keep").write_text("safe")
    monkeypatch.setattr(ts, "detect_gpu", lambda: {"vendor": "unknown"})

    def pip(cmd, **kwargs):
        if "install" in cmd:
            stage = __import__("pathlib").Path(cmd[cmd.index("--target") + 1])
            (stage / "keep").write_text("partial")
            return MagicMock(returncode=1)
        return MagicMock(returncode=0)

    monkeypatch.setattr(ts.subprocess, "Popen", pip)
    monkeypatch.setattr(diagnostics, "_read_pip_output", lambda *args: None)
    with pytest.raises(RuntimeError, match="pip"):
        ts.install_torch(variant="cpu")
    assert (site / "keep").read_text() == "safe"
    assert not list(tmp_path.glob(".xtts-torch-stage-*"))


def test_windows_tts_recovery_uses_safe_staged_installer(monkeypatch, tmp_path):
    from engine import tts_windows_wheel

    cache = {"deleted_files": [{"package": "TTS==0.22.0"}]}
    saved, calls = [], []
    monkeypatch.setattr(diagnostics, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(diagnostics, "SITE_PACKAGES", str(tmp_path / "site"))
    monkeypatch.setattr(diagnostics, "_windows_tts_repair_enabled", lambda: True)
    monkeypatch.setattr(diagnostics, "_clean_dataclasses_backport", lambda: [])
    monkeypatch.setattr(diagnostics, "load_safe_files_cache", lambda: cache)
    monkeypatch.setattr(
        diagnostics, "save_safe_files_cache", lambda value: saved.append(value.copy())
    )
    monkeypatch.setattr(diagnostics, "clear_diagnostics_cache", lambda: None)
    monkeypatch.setattr(diagnostics, "parse_requirements_txt", lambda: {"tts": "TTS==0.22.0"})
    monkeypatch.setattr(diagnostics, "run_full_diagnostics", lambda **kwargs: {"tts": "missing"})
    monkeypatch.setattr(
        tts_windows_wheel,
        "install_windows_tts",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    assert diagnostics.run_error_recovery() == ["TTS==0.22.0"]
    assert calls[0][0][0] == diagnostics.SITE_PACKAGES and calls[0][1]["_lock_held"]
    assert saved[-1]["deleted_files"] == []


def test_torch_probe_cannot_use_dependency_from_host_pythonpath(monkeypatch, tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    host = tmp_path / "foreign"
    host.mkdir()
    (host / "host_only_dependency.py").write_text("value = 1\n", encoding="utf-8")
    (target / "torch.py").write_text("import host_only_dependency\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(host))
    result = ts.torch_status(str(target))
    assert result["installed"] is False
    assert "host_only_dependency" in result["error"]


def test_torch_probe_success_with_only_target_modules(tmp_path):
    (tmp_path / "torch.py").write_text(
        "__version__ = '2.2.2+cpu'\n"
        "class version: cuda = None\n"
        "class cuda:\n    @staticmethod\n    def is_available(): return False\n",
        encoding="utf-8",
    )
    (tmp_path / "torchaudio.py").write_text("__version__ = '2.2.2+cpu'\n", encoding="utf-8")
    (tmp_path / "torchvision.py").write_text("__version__ = '0.17.2+cpu'\n", encoding="utf-8")
    status = ts.torch_status(str(tmp_path))
    assert status["installed"] and status["versions_match"] and not status["cuda_available"]
