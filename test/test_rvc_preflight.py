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
