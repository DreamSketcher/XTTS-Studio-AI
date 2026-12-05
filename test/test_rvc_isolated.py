"""Isolation, rollback, process routing and user consent; no ML downloads."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine import rvc_environment as environment, rvc_assets, rvc_isolated_install
from engine.rvc_pipeline import (
    RVCDependencyError,
    RVCPipelineError,
    RVCPostProcessor,
    _create_verified_rvc_engine,
    mark_rvc_checkpoint_trusted,
    validate_rvc_runtime,
)
from engine.staged_install import staged_install


def test_separate_stage_never_copies_existing_environment(tmp_path):
    site = tmp_path / "rvc" / "site-packages"
    site.mkdir(parents=True)
    (site / "old").write_text("preserve")
    xtts = tmp_path / "xtts" / "site-packages"
    xtts.mkdir(parents=True)
    (xtts / "torch").write_text("original")

    def fail(stage):
        assert not list(Path(stage).iterdir())
        (Path(stage) / "new").write_text("candidate")
        raise RuntimeError("bad install")

    with pytest.raises(RuntimeError, match="bad install"):
        staged_install(site, fail, lambda *a: None, copy_existing=False)
    assert (site / "old").read_text() == "preserve"
    assert (xtts / "torch").read_text() == "original"
    assert not list(site.parent.glob(".xtts-torch-stage-*"))


def test_no_host_fallback_when_isolated_runtime_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, "RVC_SITE", tmp_path / "isolated")
    monkeypatch.setattr(environment, "mode", lambda: "isolated")
    monkeypatch.setattr(environment, "is_worker", lambda: False)
    monkeypatch.setattr(
        "engine.rvc_pipeline.importlib.util.find_spec",
        lambda _: pytest.fail("shared env must not be used"),
    )
    with pytest.raises(RVCDependencyError, match="не установлено"):
        validate_rvc_runtime({"rvc_enable": True})
    assert not rvc_isolated_install.isolated_status(environment.RVC_SITE)["installed"]


def test_worker_uses_own_paths_even_when_pythonpath_is_poisoned(tmp_path):
    fake = tmp_path / "foreign"
    fake.mkdir()
    (fake / "leak.py").write_text("raise AssertionError('leaked')")
    env = dict(os.environ, PYTHONPATH=str(fake))
    script = "import importlib.util,sys; assert importlib.util.find_spec('leak') is None; print('ISOLATED')"
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", script], env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert "ISOLATED" in result.stdout
    assert "-I" in environment.worker_command() and "-S" in environment.worker_command()
    assert "PYTHONPATH" not in environment.worker_env()
    bootstrap = environment.ISOLATION_BOOTSTRAP + "print('Проверка')"
    result = subprocess.run([sys.executable, "-I", "-S", "-c", bootstrap], capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.decode("utf-8").strip() == "Проверка"


def test_worker_checks_pinned_assets_in_stable_dir_not_package_dir(tmp_path, monkeypatch):
    site = tmp_path / "site"
    pkg = site / "rvc_python"
    pkg.mkdir(parents=True)
    assets = tmp_path / "assets"
    monkeypatch.setattr(environment, "RVC_SITE", site)
    monkeypatch.setattr(environment, "RVC_ASSETS", assets)
    monkeypatch.setattr(environment, "is_worker", lambda: True)
    seen = []
    monkeypatch.setattr(rvc_assets, "require_assets", lambda path: seen.append(path))

    def original(*_):
        pytest.fail("upstream download must not run")

    module = SimpleNamespace(__file__=str(pkg / "infer.py"), download_rvc_models=original)
    instance = SimpleNamespace(lib_dir=str(pkg), vc=SimpleNamespace(lib_dir=str(pkg)))

    def create(device):
        module.download_rvc_models(str(pkg))
        return instance

    module.RVCInference = create
    assert _create_verified_rvc_engine(module, "cpu:0") is instance
    assert instance.lib_dir == str(assets.resolve())
    assert instance.vc.lib_dir == str(assets.resolve())
    assert seen == [assets.resolve()]
    assert module.download_rvc_models is original


def test_isolated_conversion_preserves_input_on_failure_and_uses_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, "mode", lambda: "isolated")
    monkeypatch.setattr(environment, "is_worker", lambda: False)
    model = tmp_path / "voice.pth"
    model.write_bytes(b"trusted checkpoint")
    mark_rvc_checkpoint_trusted(str(model))
    wav = tmp_path / "same.wav"
    wav.write_bytes(b"original")
    calls = []

    def fail(cmd, **kwargs):
        calls.append((cmd, kwargs))
        Path(cmd[cmd.index("--output") + 1]).write_bytes(b"bad")
        return SimpleNamespace(returncode=1, stdout="", stderr="failure")

    monkeypatch.setattr("engine.rvc_pipeline.subprocess.run", fail)
    proc = RVCPostProcessor(models_dir=str(tmp_path))
    with pytest.raises(RVCPipelineError, match="failure"):
        proc.run_inference_via_lib(str(wav), str(wav), "voice")
    assert wav.read_bytes() == b"original"
    assert not list(tmp_path.glob(".rvc-convert-*"))
    assert "-I" in calls[0][0] and "-S" in calls[0][0]
    assert calls[0][1]["env"]["XTTS_RVC_ISOLATED_WORKER"] == "1"

    def success(cmd, **kwargs):
        Path(cmd[cmd.index("--output") + 1]).write_bytes(b"converted")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("engine.rvc_pipeline.subprocess.run", success)
    assert proc.run_inference_via_lib(str(wav), str(wav), "voice") == str(wav)
    assert wav.read_bytes() == b"converted"


def test_choose_runtime_cancel_and_schedule_without_changing_active_mode(monkeypatch):
    pytest.importorskip("tkinter")
    from engine.gui import rvc_install_prompt as prompt
    import engine.updater

    settings = {"rvc_runtime_mode": "shared"}
    saved = []
    monkeypatch.setattr(prompt, "load_settings", lambda: settings.copy())
    monkeypatch.setattr(prompt, "save_settings", lambda value: saved.append(dict(value)) or True)
    monkeypatch.setattr(engine.updater, "restart", lambda: None)
    monkeypatch.setattr(prompt.messagebox, "askyesnocancel", lambda *a, **k: None)
    assert not prompt.request_rvc_install_restart(object())
    assert not saved
    monkeypatch.setattr(prompt.messagebox, "askyesnocancel", lambda *a, **k: True)
    assert prompt.request_rvc_install_restart(object())
    assert saved[-1]["install_rvc_mode"] == "isolated"
    assert saved[-1]["rvc_runtime_mode"] == "shared"
    monkeypatch.setattr(prompt.messagebox, "askyesnocancel", lambda *a, **k: False)
    assert prompt.request_rvc_install_restart(object())
    assert saved[-1]["install_rvc_mode"] == "shared"


def test_selected_isolated_mode_controls_displayed_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, "RVC_SITE", tmp_path)
    monkeypatch.setattr(environment, "mode", lambda: "isolated")
    original = {"torch": True, "rvc_python": True}
    result = environment.update_selected_diagnostic(original)
    assert result["rvc_python"] is not True
    assert original["rvc_python"] is True
    (tmp_path / "rvc_python").mkdir()
    (tmp_path / "rvc_python" / "infer.py").touch()
    monkeypatch.setattr(rvc_isolated_install, "isolated_status", lambda: {"installed": True})
    assert (
        environment.update_selected_diagnostic({"rvc_python": "shared missing"})["rvc_python"]
        is True
    )
    monkeypatch.setattr(
        rvc_isolated_install,
        "isolated_status",
        lambda: {"installed": False, "error": "broken stack"},
    )
    assert (
        environment.update_selected_diagnostic({"rvc_python": True})["rvc_python"] == "broken stack"
    )


def test_seed_pins_torch_numpy_and_prevents_unneeded_torch_reinstall(tmp_path, monkeypatch):
    from engine.env_core import rvc_setup
    from engine.env_core import diagnostics

    calls = []
    frozen = {name: f"{name}==1.0" for name in rvc_isolated_install._SEED_PACKAGES}
    frozen["numpy"] = "numpy==1.26.4"
    monkeypatch.setattr(diagnostics, "parse_requirements_txt", lambda: frozen)
    monkeypatch.setattr(rvc_setup, "PORTABLE_TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(
        rvc_setup, "_build_rvc_constraints", lambda frozen, stage: ["numpy==1.26.4", "torch==2.2.2"]
    )
    monkeypatch.setattr(rvc_setup, "_install_rvc", lambda *_: None)
    monkeypatch.setattr(
        rvc_setup, "_run_pip_capture", lambda cmd, *args: calls.append(cmd) or (0, "")
    )
    rvc_isolated_install._seed(str(tmp_path / "stage"), "cpu")
    assert "numpy==1.26.4" in calls[0]
    assert "torch==2.2.2" in calls[0]
    assert "--extra-index-url" not in calls[1]
    assert "--constraint" in calls[1]


def test_probe_preserves_stage_if_process_tree_cannot_be_stopped(tmp_path, monkeypatch):
    from engine.cancellable_process import ProcessTreeStopError
    import threading

    def unsafe(*args, **kwargs):
        raise ProcessTreeStopError("child still running")

    monkeypatch.setattr(rvc_isolated_install, "run_cancellable", unsafe)
    with pytest.raises(ProcessTreeStopError, match="child still running"):
        rvc_isolated_install.isolated_status(tmp_path, cancel_event=threading.Event())


def test_isolated_seed_includes_pkg_resources_provider():
    # pyworld imports pkg_resources; -I -S must not fall back to the host.
    assert "setuptools" in rvc_isolated_install._SEED_PACKAGES


def test_upstream_conversion_tuple_exposes_original_error_and_restores_method():
    from engine.rvc_pipeline import _infer_file_with_upstream_errors

    def original(**kwargs):
        return ("Traceback: original failure", (None, None))

    vc = SimpleNamespace(vc_single=original)
    engine = SimpleNamespace(vc=vc, infer_file=lambda *_: vc.vc_single())
    with pytest.raises(RVCPipelineError, match="original failure"):
        _infer_file_with_upstream_errors(engine, "in.wav", "out.wav")
    assert vc.vc_single is original


def test_upstream_conversion_success_passthrough():
    from engine.rvc_pipeline import _infer_file_with_upstream_errors

    result = object()

    def original(**kwargs):
        return result

    vc = SimpleNamespace(vc_single=original)
    engine = SimpleNamespace(vc=vc, infer_file=lambda *_: vc.vc_single())
    assert _infer_file_with_upstream_errors(engine, "in.wav", "out.wav") is result
    assert vc.vc_single is original


def test_rvc_cpu_request_overrides_upstream_mps_without_mutating_singleton():
    from engine.rvc_pipeline import _honor_cpu_device

    original = SimpleNamespace(device="mps", is_half=True, x_pad=3)
    vc = SimpleNamespace(config=original)
    engine = SimpleNamespace(config=original, vc=vc, device="cpu:0")
    _honor_cpu_device(engine, "cpu:0")
    assert original.device == "mps" and original.is_half is True
    assert engine.config is vc.config and engine.config is not original
    assert engine.config.device == engine.device == "cpu"
    assert engine.config.is_half is False
    assert (
        engine.config.x_pad,
        engine.config.x_query,
        engine.config.x_center,
        engine.config.x_max,
    ) == (1, 6, 38, 41)


def test_rvc_gpu_request_keeps_upstream_configuration():
    from engine.rvc_pipeline import _honor_cpu_device

    config = SimpleNamespace(device="cuda:0")
    engine = SimpleNamespace(config=config, vc=SimpleNamespace(config=config), device="cuda:0")
    _honor_cpu_device(engine, "cuda:0")
    assert engine.config is config and engine.vc.config is config


def test_rvc_effective_device_diagnostics_reports_upstream_selection():
    from engine.rvc_pipeline import _rvc_effective_device

    assert (
        _rvc_effective_device(SimpleNamespace(config=SimpleNamespace(device="cuda:0"))) == "cuda:0"
    )
    assert _rvc_effective_device(SimpleNamespace(config=SimpleNamespace(device="cpu"))) == "cpu"
    assert _rvc_effective_device(SimpleNamespace()) is None
