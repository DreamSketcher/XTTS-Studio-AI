"""Diagnostics are opt-in, persisted, and never contain submitted speech text."""

import threading
from unittest.mock import patch

from engine import diagnostics
from engine.gui import theme_manager
from engine.rvc_pipeline import RVCSelectionError, validate_rvc_selection
import pytest


@pytest.fixture
def theme_file(tmp_path, monkeypatch):
    path = tmp_path / "theme.json"
    monkeypatch.setattr(theme_manager, "THEME_FILE", str(path))
    return path


def test_setting_is_off_by_default_and_survives_other_theme_writes(theme_file):
    assert not diagnostics.enabled()
    assert theme_manager.set_diagnostics_enabled(True)
    assert diagnostics.enabled()
    theme_manager.save_theme({"sidebar_side": "right"})
    assert diagnostics.enabled()
    assert theme_manager.load_theme()["diagnostics_enabled"] is True
    assert theme_manager.set_diagnostics_enabled(False)
    assert not diagnostics.enabled()
    assert theme_manager._read_json()["sidebar_side"] == "right"


def test_disabled_emits_nothing_and_enabled_errors_show_trace_redacting_url_secrets(
    theme_file, capsys
):
    diagnostics.emit("hidden", "text")
    assert capsys.readouterr().out == ""
    theme_manager.set_diagnostics_enabled(True)
    try:
        raise ValueError("https://user:password@example.org/model?token=abc")
    except ValueError as error:
        diagnostics.emit("problem", "network", error=error)
    result = capsys.readouterr().out
    assert "[Диагностика" in result and "Traceback" in result and "ValueError" in result
    assert "password" not in result and "token=abc" not in result
    assert "example.org/model?[redacted]" in result
    theme_manager.set_diagnostics_enabled(False)
    diagnostics.emit("off again")
    assert capsys.readouterr().out == ""


def test_missing_rvc_preflight_logs_resolution_without_exposing_speech(
    theme_file, tmp_path, capsys
):
    theme_manager.set_diagnostics_enabled(True)
    with pytest.raises(RVCSelectionError):
        validate_rvc_selection(
            {"rvc_enable": True, "rvc_model": "NatanaelCano", "text": "SECRET SPOKEN TEXT"},
            str(tmp_path / "models"),
        )
    output = capsys.readouterr().out
    assert "RVC preflight" in output and "NatanaelCano.pth" in output
    assert "file_exists=False" in output and "pipeline=" in output
    assert "SECRET SPOKEN TEXT" not in output


def test_diagnostic_worker_writes_are_atomic(theme_file):
    theme_manager.set_diagnostics_enabled(True)

    class Stream:
        def __init__(self):
            self.writes = []

        def write(self, text):
            self.writes.append(text)

        def flush(self):
            pass

    stream = Stream()
    with patch("sys.stdout", stream):
        threads = [
            threading.Thread(target=diagnostics.emit, args=("worker", str(i))) for i in range(10)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert len(stream.writes) == 10
    assert all(s.startswith("[Диагностика") and s.endswith("\n") for s in stream.writes)
