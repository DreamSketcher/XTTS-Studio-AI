"""Validate RVC selection without loading any ML models or Tk windows."""

from unittest.mock import MagicMock

import pytest

from engine.rvc_pipeline import RVCSelectionError, validate_rvc_selection


def test_disabled_rvc_ignores_stale_or_missing_model(tmp_path):
    validate_rvc_selection({"rvc_enable": False, "rvc_model": "gone"}, str(tmp_path))
    validate_rvc_selection(None, str(tmp_path))


@pytest.mark.parametrize("name", [None, "", "Не выбрана", "../model", r"C:\\model", "name.pth"])
def test_invalid_rvc_selection_rejected(tmp_path, name):
    with pytest.raises(RVCSelectionError) as err:
        validate_rvc_selection({"rvc_enable": True, "rvc_model": name}, str(tmp_path))
    assert err.value.reason == "selection"


def test_missing_file_and_directory_rejected_with_expected_path(tmp_path):
    (tmp_path / "missing.pth").mkdir()
    with pytest.raises(RVCSelectionError) as err:
        validate_rvc_selection({"rvc_enable": True, "rvc_model": "missing"}, str(tmp_path))
    assert err.value.reason == "missing"
    assert err.value.model_path == str(tmp_path / "missing.pth")
    assert "отключите RVC" in str(err.value)


def test_existing_file_is_accepted_without_automatically_trusting_it(tmp_path):
    (tmp_path / "voice.pth").write_bytes(b"data")
    validate_rvc_selection({"rvc_enable": True, "rvc_model": "voice"}, str(tmp_path))
    assert not (tmp_path / "voice.pth.trust.json").exists()


def test_dialog_reports_missing_file_and_disabled_rvc_does_not_show_error(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from engine.gui import rvc_validation

    monkeypatch.setattr(rvc_validation, "BASE_DIR", str(tmp_path))
    showerror = MagicMock()
    monkeypatch.setattr(rvc_validation.messagebox, "showerror", showerror)
    parent = object()
    assert not rvc_validation.confirm_rvc_selection(
        {"rvc_enable": True, "rvc_model": "NatanaelCano"}, parent
    )
    assert str(tmp_path / "models" / "rvc" / "NatanaelCano.pth") in showerror.call_args.args[1]
    assert showerror.call_args.kwargs["parent"] is parent
    showerror.reset_mock()
    assert rvc_validation.confirm_rvc_selection({"rvc_enable": False}, parent)
    showerror.assert_not_called()


def test_tts_preflight_runs_before_loading_model_in_separate_process(tmp_path):
    import subprocess
    import sys

    script = r"""
import sys, types
sys.modules['torch'] = types.ModuleType('torch')
import engine.tts as tts
tts.path = lambda *parts: __import__('os').path.join(sys.argv[1], *parts)
tts.get_tts = lambda: (_ for _ in ()).throw(AssertionError('model should not load'))
try:
    tts.run_tts('hello', 'unused.wav', quality_params={'rvc_enable': True, 'rvc_model': 'missing'})
except RuntimeError as error:
    assert 'RVC-модель не найдена' in str(error), str(error)
    assert 'отключите RVC' in str(error), str(error)
else:
    raise AssertionError('missing RVC model was accepted')
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr


def test_missing_rvc_runtime_is_rejected_without_importing_ml(monkeypatch):
    from engine.rvc_pipeline import RVCDependencyError, validate_rvc_runtime

    seen = []
    monkeypatch.setattr(
        "engine.rvc_pipeline.importlib.util.find_spec", lambda name: seen.append(name)
    )
    validate_rvc_runtime({"rvc_enable": False})
    assert seen == []
    with pytest.raises(RVCDependencyError, match="rvc-python не установлена"):
        validate_rvc_runtime({"rvc_enable": True})
    assert seen == ["rvc_python"]
    monkeypatch.setattr("engine.rvc_pipeline.importlib.util.find_spec", lambda _: object())
    validate_rvc_runtime({"rvc_enable": True})


def test_tts_rejects_missing_rvc_runtime_before_loading_xtts(tmp_path):
    import subprocess
    import sys
    import os

    model = tmp_path / "models" / "rvc" / "voice.pth"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    script = r"""
import sys, types, os
sys.modules['torch'] = types.ModuleType('torch')
import engine.tts as tts
import engine.rvc_pipeline as pipeline
pipeline.importlib.util.find_spec = lambda name: None
tts.path = lambda *parts: os.path.join(sys.argv[1], *parts)
tts.get_tts = lambda: (_ for _ in ()).throw(AssertionError('model should not load'))
try:
    tts.run_tts('hello', 'unused.wav', quality_params={'rvc_enable': True, 'rvc_model': 'voice'})
except RuntimeError as error:
    assert 'rvc-python не установлена' in str(error), str(error)
else:
    raise AssertionError('missing RVC runtime was accepted')
"""
    env = dict(os.environ, PYTHONUTF8="1")
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        env=env,
    )
    assert result.returncode == 0, result.stderr


def test_gui_offers_install_without_queueing(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from engine.gui import rvc_validation, rvc_install_prompt

    model = tmp_path / "models" / "rvc" / "voice.pth"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    monkeypatch.setattr(rvc_validation, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr("engine.rvc_pipeline.importlib.util.find_spec", lambda _: None)
    ask = MagicMock(return_value=False)
    restart = MagicMock()
    monkeypatch.setattr(rvc_validation.messagebox, "askyesno", ask)
    monkeypatch.setattr(rvc_install_prompt, "request_rvc_install_restart", restart)
    assert not rvc_validation.confirm_rvc_selection(
        {"rvc_enable": True, "rvc_model": "voice"}, object()
    )
    ask.assert_called_once()
    restart.assert_not_called()
    ask.return_value = True
    assert not rvc_validation.confirm_rvc_selection(
        {"rvc_enable": True, "rvc_model": "voice"}, object()
    )
    restart.assert_called_once()


def test_restart_install_is_scheduled_only_if_settings_save_succeeds(monkeypatch):
    pytest.importorskip("tkinter")
    from engine.gui import rvc_install_prompt
    import engine.updater

    save = MagicMock(return_value=False)
    error = MagicMock()
    restart = MagicMock()
    monkeypatch.setattr(rvc_install_prompt, "load_settings", lambda: {"other": 12})
    monkeypatch.setattr(rvc_install_prompt, "save_settings", save)
    monkeypatch.setattr(rvc_install_prompt.messagebox, "showerror", error)
    monkeypatch.setattr(engine.updater, "restart", restart)
    assert not rvc_install_prompt.request_rvc_install_restart(object(), runtime_mode="shared")
    restart.assert_not_called()
    error.assert_called_once()
    save.return_value = True
    assert rvc_install_prompt.request_rvc_install_restart(object(), runtime_mode="shared")
    restart.assert_called_once()
    assert save.call_args.args[0] == {
        "other": 12,
        "install_rvc_on_startup": True,
        "install_rvc_mode": "shared",
    }


def test_tts_rejects_unverified_rvc_assets_before_loading_xtts(tmp_path):
    import os
    import subprocess
    import sys

    model = tmp_path / "models" / "rvc" / "voice.pth"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    script = r"""
import sys, types, os
sys.modules['torch'] = types.ModuleType('torch')
import engine.tts as tts
import engine.rvc_pipeline as pipeline
import engine.rvc_assets as assets
pipeline.importlib.util.find_spec = lambda name: object()
assets.package_dir = lambda: sys.argv[1]
tts.path = lambda *parts: os.path.join(sys.argv[1], *parts)
tts.get_tts = lambda: (_ for _ in ()).throw(AssertionError('model should not load'))
try:
    tts.run_tts('hello', 'unused.wav', quality_params={'rvc_enable': True, 'rvc_model': 'voice'})
except RuntimeError as error:
    assert 'Вспомогательные файлы RVC' in str(error), str(error)
else:
    raise AssertionError('missing assets were accepted')
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        env=dict(os.environ, PYTHONUTF8="1"),
    )
    assert result.returncode == 0, result.stderr


def test_explicit_rvc_repair_is_scheduled_and_cleared_on_restart_failure(monkeypatch):
    pytest.importorskip("tkinter")
    from engine.gui import rvc_install_prompt
    import engine.updater

    settings = {"other": 1}
    saved = []
    monkeypatch.setattr(rvc_install_prompt, "load_settings", lambda: settings)
    monkeypatch.setattr(
        rvc_install_prompt, "save_settings", lambda value: saved.append(dict(value)) or True
    )
    monkeypatch.setattr(
        engine.updater, "restart", lambda: (_ for _ in ()).throw(RuntimeError("failed"))
    )
    monkeypatch.setattr(rvc_install_prompt.messagebox, "showerror", lambda *args, **kwargs: None)
    assert not rvc_install_prompt.request_rvc_install_restart(
        object(), force_repair=True, runtime_mode="isolated"
    )
    assert saved[0]["repair_rvc_on_startup"] is True
    assert "repair_rvc_on_startup" not in saved[-1]
    assert not saved[-1]["install_rvc_on_startup"]
