from pathlib import Path

import pytest

from engine import first_run
from engine.install_lock import InstallLock


@pytest.fixture
def setup(tmp_path, monkeypatch):
    target = tmp_path / "site-packages"
    requirements = tmp_path / "requirements.txt"
    requirements.write_text(
        "numpy==1.26.4\ntorch==2.2.2\ntorchaudio==2.2.2\ntorchvision==0.17.2\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(first_run, "_needs_windows_tts", lambda: False)
    monkeypatch.setattr(first_run, "TARGET", target)
    monkeypatch.setattr(first_run, "REQUIREMENTS", requirements)
    monkeypatch.setattr("engine.install_lock.INSTALL_LOCK", InstallLock(str(tmp_path / "lock")))
    return target, requirements


def test_first_run_installs_in_stage_and_checks_before_and_after(setup, monkeypatch):
    target, _ = setup
    commands, checked = [], []

    def pip(args, callback):
        stage = Path(args[args.index("--target") + 1])
        assert stage != target
        assert not target.exists()
        commands.append(args)
        (stage / "package").write_text("built")

    def verify(path, result):
        checked.append(Path(path))
        assert result is True and (Path(path) / "package").exists()

    monkeypatch.setattr(first_run, "_run_pip", pip)
    monkeypatch.setattr(first_run, "_verify_target", verify)
    assert first_run.install_first_environment()
    assert checked[0] != target and checked[1] == target
    assert len(commands) == 2
    assert all("--no-deps" in args for args in commands)
    assert "https://download.pytorch.org/whl/cpu" in commands[1]
    assert (target / "package").read_text() == "built"


def test_first_run_failed_pip_discards_stage(setup, monkeypatch):
    target, _ = setup

    def pip(args, callback):
        stage = Path(args[args.index("--target") + 1])
        (stage / "partial").write_text("not valid")
        raise RuntimeError("network failure")

    monkeypatch.setattr(first_run, "_run_pip", pip)
    with pytest.raises(RuntimeError, match="network failure"):
        first_run.install_first_environment()
    assert not target.exists()
    assert not list(target.parent.glob(".xtts-torch-stage-*"))


def test_first_run_failed_post_promotion_rolls_back_empty_target(setup, monkeypatch):
    target, _ = setup
    target.mkdir()
    monkeypatch.setattr(first_run, "_run_pip", lambda args, cb: None)
    calls = []

    def verify(path, result):
        calls.append(path)
        if len(calls) == 2:
            raise RuntimeError("post promotion failed")

    monkeypatch.setattr(first_run, "_verify_target", verify)
    with pytest.raises(RuntimeError, match="post promotion failed"):
        first_run.install_first_environment()
    assert target.is_dir() and list(target.iterdir()) == []


def test_first_run_never_overwrites_existing_environment(setup, monkeypatch):
    target, _ = setup
    target.mkdir()
    (target / "keep").write_text("safe")
    monkeypatch.setattr(first_run, "_run_pip", lambda *args: pytest.fail("pip must not run"))
    with pytest.raises(RuntimeError, match="пустое окружение"):
        first_run.install_first_environment()
    assert (target / "keep").read_text() == "safe"


@pytest.mark.parametrize(
    "extra",
    [
        "--extra-index-url https://example.org",
        "demo>=1",
        "demo @ https://example.org/w.whl",
        "torch==2.3.0",
        'torch==2.2.2; sys_platform == "win32"',
    ],
)
def test_first_run_rejects_unsafe_requirements(setup, extra):
    _, requirements = setup
    if extra.startswith("torch=="):
        requirements.write_text(requirements.read_text().replace("torch==2.2.2", extra))
    else:
        requirements.write_text(requirements.read_text() + extra + "\n")
    with pytest.raises(ValueError):
        first_run._requirements_without_torch(requirements)


def test_first_run_uses_real_project_requirements():
    lines = first_run._requirements_without_torch(
        Path(__file__).resolve().parents[1] / "requirements.txt"
    )
    assert "numpy==1.26.4" in lines
    assert "setuptools==80.9.0" in lines
    assert not any(line.startswith("torch==") for line in lines)


def test_probe_fails_without_packages_in_target(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    with pytest.raises(RuntimeError, match="Проверка базовых зависимостей"):
        first_run._verify_target(tmp_path, True)


def _startup_function(site, ask, monkeypatch):
    import ast
    import os
    import sys
    import traceback
    import types
    from unittest.mock import MagicMock
    from engine import env_setup, settings_store
    from engine.env_core.diagnostics import CRITICAL_COMPONENTS

    source = (Path(__file__).resolve().parents[1] / "gui.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    guard = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "_ensure_dependencies_before_startup"
    )
    code = ast.fix_missing_locations(ast.Module(body=[guard], type_ignores=[]))
    tk = types.ModuleType("tkinter")
    tk.Tk = MagicMock()
    tk.messagebox = types.SimpleNamespace(askyesno=ask)
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setattr(settings_store, "load_settings", lambda: {})
    monkeypatch.setattr(
        env_setup,
        "run_full_diagnostics",
        lambda force_refresh=False: {name: True for name in CRITICAL_COMPONENTS},
    )
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.delenv("OPEN_UPDATES_ON_STARTUP", raising=False)
    installs = []

    def install(broken, initial_install=False):
        installs.append((broken, initial_install))
        Path(site).mkdir(parents=True)
        (Path(site) / "installed").touch()

    namespace = {
        "sys": sys,
        "os": os,
        "traceback": traceback,
        "SITE_PACKAGES": str(site),
        "OPEN_UPDATES_ON_STARTUP": False,
        "_show_startup_recovery_window": install,
        "_run_scan_with_splash": lambda f: f(),
        "_log_startup_error": lambda _: None,
        "_startup_dependency_failure": lambda message: (_ for _ in ()).throw(SystemExit(1)),
    }
    exec(compile(code, "gui.py", "exec"), namespace)
    return namespace[guard.name], installs


def test_initial_install_requires_user_consent(tmp_path, monkeypatch):
    guard, installs = _startup_function(
        tmp_path / "site", lambda *args, **kwargs: False, monkeypatch
    )
    with pytest.raises(SystemExit) as exc:
        guard()
    assert exc.value.code == 0
    assert installs == []
    assert not (tmp_path / "site").exists()


def test_initial_install_is_followed_by_diagnostics(tmp_path, monkeypatch):
    guard, installs = _startup_function(
        tmp_path / "site", lambda *args, **kwargs: True, monkeypatch
    )
    guard()
    assert installs == [(["базовое окружение"], True)]


def test_real_pip_installs_local_wheel_in_target(tmp_path, monkeypatch):
    import csv
    import io
    import zipfile

    wheel = tmp_path / "xtts_sample-1.0-py3-none-any.whl"
    files = {
        "xtts_sample.py": b"value = 42\n",
        "xtts_sample-1.0.dist-info/METADATA": b"Metadata-Version: 2.1\nName: xtts-sample\nVersion: 1.0\n",
        "xtts_sample-1.0.dist-info/WHEEL": b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record_name = "xtts_sample-1.0.dist-info/RECORD"
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    for name in [*files, record_name]:
        writer.writerow([name, "", ""])
    files[record_name] = record.getvalue().encode()
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    target = tmp_path / "target"
    monkeypatch.setenv("PIP_INDEX_URL", "https://invalid.example")
    output = []
    first_run._run_pip(
        ["install", "--no-index", "--no-deps", "--target", str(target), str(wheel)], output.append
    )
    assert (target / "xtts_sample.py").read_text() == "value = 42\n"
    assert any("Successfully installed" in line for line in output)


def test_initial_install_failure_stops_before_diagnostics(tmp_path, monkeypatch):
    guard, installs = _startup_function(
        tmp_path / "site", lambda *args, **kwargs: True, monkeypatch
    )
    guard.__globals__["_show_startup_recovery_window"] = lambda *args, **kwargs: None
    guard.__globals__["_run_scan_with_splash"] = lambda f: pytest.fail(
        "must not continue after failure"
    )
    with pytest.raises(SystemExit) as exc:
        guard()
    assert exc.value.code == 1
    assert not installs


def test_incomplete_diagnostics_do_not_allow_start(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    (site / "installed").touch()
    guard, _ = _startup_function(site, lambda *args, **kwargs: True, monkeypatch)
    guard.__globals__["_run_scan_with_splash"] = lambda f: {}
    with pytest.raises(SystemExit) as exc:
        guard()
    assert exc.value.code == 1


def test_pip_failure_reports_code_and_last_output(monkeypatch):
    class FakeProcess:
        stdout = iter(["collecting package\n", "ERROR: no space left\n"])
        returncode = 1

        def wait(self):
            return self.returncode

    monkeypatch.setattr(first_run.subprocess, "Popen", lambda *args, **kwargs: FakeProcess())
    with pytest.raises(RuntimeError, match="no space left") as exc:
        first_run._run_pip(["install", "some-package"], None)
    assert "кодом 1" in str(exc.value)


def test_unreported_first_install_failure_is_visible(tmp_path, monkeypatch):
    guard, _ = _startup_function(tmp_path / "site", lambda *args, **kwargs: True, monkeypatch)
    guard.__globals__["_show_startup_recovery_window"] = lambda *args, **kwargs: {"reported": False}
    messages = []

    def report(message):
        messages.append(message)
        raise SystemExit(1)

    guard.__globals__["_startup_dependency_failure"] = report
    with pytest.raises(SystemExit):
        guard()
    assert "Базовое окружение не установлено" in messages[0]
    assert "logs/" in messages[0]


def test_windows_first_run_uses_tts_wheel_not_sdist(setup, monkeypatch, tmp_path):
    from engine import tts_windows_wheel

    target, requirements = setup
    requirements.write_text(requirements.read_text() + "TTS==0.22.0\n")
    monkeypatch.setattr(first_run, "_needs_windows_tts", lambda: True)
    captured = []

    def pip(args, callback):
        captured.append(args)
        if "-r" in args:
            text = Path(args[args.index("-r") + 1]).read_text(encoding="utf-8")
            assert "TTS==0.22.0" not in text

    monkeypatch.setattr(first_run, "_run_pip", pip)
    monkeypatch.setattr(first_run, "_verify_target", lambda *args: None)
    monkeypatch.setattr(
        tts_windows_wheel, "prepare_wheel", lambda *args: tmp_path / "TTS-0.22.0-py3-none-any.whl"
    )
    assert first_run.install_first_environment()
    assert len(captured) == 3
    assert captured[1][-1].endswith("TTS-0.22.0-py3-none-any.whl")
    assert "--no-index" in captured[1] and "--no-deps" in captured[1]
    assert target.exists()


def test_windows_tts_pin_must_be_exact(setup):
    _, requirements = setup
    with pytest.raises(ValueError, match="отсутствует TTS"):
        first_run._requirements_without_torch(requirements, windows_tts=True)
    requirements.write_text(requirements.read_text() + "TTS==0.24.3\n")
    with pytest.raises(ValueError, match="фиксация TTS"):
        first_run._requirements_without_torch(requirements, windows_tts=True)


@pytest.mark.parametrize("consent", [True, False])
def test_missing_vc_runtime_stops_before_pip_and_requires_consent(tmp_path, monkeypatch, consent):
    import sys
    import types
    import webbrowser
    from engine import windows_vc_runtime

    ask_calls, opened = [], []

    def ask(*args, **kwargs):
        ask_calls.append(args)
        return consent

    guard, installs = _startup_function(tmp_path / "site", ask, monkeypatch)
    guard.__globals__["sys"] = types.SimpleNamespace(platform="win32", exit=sys.exit, path=[])
    monkeypatch.setattr(windows_vc_runtime, "missing_runtime", lambda target: ["msvcp140.dll"])
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    with pytest.raises(SystemExit) as exc:
        guard()
    assert exc.value.code == 1 and not installs
    assert len(ask_calls) == 1 and "msvcp140.dll" in ask_calls[0][1]
    assert opened == ([windows_vc_runtime.OFFICIAL_URL] if consent else [])


def test_direct_windows_install_fails_before_pip_if_vc_runtime_missing(setup, monkeypatch):
    import types
    from engine import windows_vc_runtime

    target, _ = setup
    monkeypatch.setattr(first_run, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setattr(windows_vc_runtime, "missing_runtime", lambda path: ["msvcp140.dll"])
    monkeypatch.setattr(first_run, "_run_pip", lambda *args: pytest.fail("pip must not start"))
    with pytest.raises(RuntimeError, match="msvcp140.dll") as exc:
        first_run.install_first_environment()
    assert windows_vc_runtime.OFFICIAL_URL in str(exc.value)
    assert not target.exists()


def test_requested_rvc_install_occurs_at_startup_only_once(tmp_path, monkeypatch):
    from engine import settings_store

    site = tmp_path / "site"
    site.mkdir()
    (site / "existing").touch()
    guard, _ = _startup_function(site, lambda *args, **kwargs: True, monkeypatch)
    settings = {"install_rvc_on_startup": True}
    saved = []
    calls = []
    monkeypatch.setattr(settings_store, "load_settings", lambda: dict(settings))
    monkeypatch.setattr(
        settings_store, "save_settings", lambda value: saved.append(dict(value)) or True
    )
    guard.__globals__["_show_startup_recovery_window"] = lambda *a, **kw: calls.append((a, kw)) or {
        "ok": True
    }
    guard()
    assert saved[0]["install_rvc_on_startup"] is False
    assert calls == [((["rvc-python"],), {"rvc_install": True})]


def test_rvc_install_does_not_start_if_request_cannot_be_cleared(tmp_path, monkeypatch):
    from engine import settings_store

    site = tmp_path / "site"
    site.mkdir()
    guard, _ = _startup_function(site, lambda *args, **kwargs: True, monkeypatch)
    monkeypatch.setattr(settings_store, "load_settings", lambda: {"install_rvc_on_startup": True})
    monkeypatch.setattr(settings_store, "save_settings", lambda value: False)
    calls = []
    guard.__globals__["_show_startup_recovery_window"] = lambda *a, **kw: calls.append((a, kw))
    with pytest.raises(SystemExit):
        guard()
    assert not calls


@pytest.mark.parametrize(
    "outcome,expected", [({"ok": True}, "isolated"), ({"ok": False}, "shared")]
)
def test_rvc_runtime_changes_only_after_success(tmp_path, monkeypatch, outcome, expected):
    from engine import settings_store

    site = tmp_path / "site"
    site.mkdir()
    (site / "existing").touch()
    guard, _ = _startup_function(site, lambda *args, **kwargs: True, monkeypatch)
    settings = {
        "install_rvc_on_startup": True,
        "install_rvc_mode": "isolated",
        "rvc_runtime_mode": "shared",
    }
    saved = []

    def save(value):
        settings.clear()
        settings.update(value)
        saved.append(dict(value))
        return True

    monkeypatch.setattr(settings_store, "load_settings", lambda: dict(settings))
    monkeypatch.setattr(settings_store, "save_settings", save)
    calls = []
    guard.__globals__["_show_startup_recovery_window"] = (
        lambda *a, **kw: calls.append((a, kw)) or outcome
    )
    guard()
    assert settings["rvc_runtime_mode"] == expected
    assert calls[0][1]["rvc_mode"] == "isolated"
    assert saved[0]["rvc_runtime_mode"] == "shared"


def test_macos_tcl8_uses_compatible_dnd_without_changing_windows_or_linux(tmp_path):
    requirements = tmp_path / "requirements.txt"
    requirements.write_text(
        "torch==2.2.2\ntorchaudio==2.2.2\ntorchvision==0.17.2\n" "tkinterdnd2==0.4.4.1\n",
        encoding="utf-8",
    )
    assert "tkinterdnd2==0.4.3" in first_run._requirements_without_torch(
        requirements, platform="darwin"
    )
    for platform in ("win32", "linux"):
        assert "tkinterdnd2==0.4.4.1" in first_run._requirements_without_torch(
            requirements, platform=platform
        )
