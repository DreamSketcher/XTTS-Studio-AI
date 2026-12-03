import sys
import types

from engine import startup_errors


def test_write_startup_error_appends_and_creates_log(tmp_path):
    first = startup_errors.write_startup_error(tmp_path, "first traceback")
    second = startup_errors.write_startup_error(tmp_path, "second traceback")
    assert first == second
    text = (tmp_path / "logs/startup_recovery_error.log").read_text(encoding="utf-8")
    assert "first traceback" in text and "second traceback" in text


def test_unwritable_log_is_not_misrepresented(tmp_path, monkeypatch):
    (tmp_path / "logs").write_text("not a directory")
    shown = []
    monkeypatch.setattr(startup_errors, "show_startup_error", lambda msg: shown.append(msg))
    try:
        raise RuntimeError("setup exploded")
    except RuntimeError:
        startup_errors.report_unhandled(tmp_path, *sys.exc_info())
    assert "setup exploded" in shown[0]
    assert "Не удалось записать журнал" in shown[0]


def test_unhandled_failure_saves_traceback_and_displays_message(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(startup_errors, "show_startup_error", lambda msg: shown.append(msg))
    try:
        raise ValueError("missing runtime")
    except ValueError:
        startup_errors.report_unhandled(tmp_path, *sys.exc_info())
    assert "ValueError: missing runtime" in shown[0]
    assert "startup_recovery_error.log" in shown[0]
    assert "ValueError: missing runtime" in (
        tmp_path / "logs/startup_recovery_error.log"
    ).read_text(encoding="utf-8")


def test_dialog_falls_back_to_stderr_when_tk_is_broken(monkeypatch, capsys):
    tk = types.ModuleType("tkinter")
    tk.Tk = lambda: (_ for _ in ()).throw(RuntimeError("headless"))
    tk.messagebox = types.SimpleNamespace()
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setattr(startup_errors.os, "name", "posix")
    assert not startup_errors.show_startup_error("failure")
    assert "failure" in capsys.readouterr().err
