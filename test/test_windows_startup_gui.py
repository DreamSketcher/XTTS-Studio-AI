"""End-to-end startup windows on real Windows Tk, isolated from pytest's process."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(os.name != "nt", reason="requires Windows Tk desktop")
def test_startup_windows_keep_tk_on_owner_thread_and_cancel_all_timers(tmp_path):
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", str(Path(__file__).resolve()), str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=100,
        env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "STARTUP_TK_OK" in result.stdout
    assert "invalid command name" not in result.stderr
    assert "Tcl_AsyncDelete" not in result.stderr


def _windows_child(temp_dir):
    import ast
    import gc
    import threading
    import time
    import traceback
    import types
    import tkinter as tk
    from tkinter import messagebox, ttk

    import engine
    import engine.first_run as first_run
    import engine.install_lock as install_lock
    import engine.ffmpeg_setup as ffmpeg_setup
    import engine.gui

    main_thread = threading.get_ident()
    violations = []
    callbacks = []
    determinate = []
    original_configure = ttk.Progressbar.configure

    def checked_progress(self, *args, **kwargs):
        if kwargs.get("mode") == "determinate":
            determinate.append((kwargs.get("maximum"), kwargs.get("value")))
        return original_configure(self, *args, **kwargs)

    ttk.Progressbar.configure = checked_progress
    original_after = tk.Misc.after
    original_cancel = tk.Misc.after_cancel
    original_root = tk.Tk

    def checked_after(self, *args, **kwargs):
        if threading.get_ident() != main_thread:
            violations.append("after from worker")
        return original_after(self, *args, **kwargs)

    def checked_cancel(self, *args, **kwargs):
        if threading.get_ident() != main_thread:
            violations.append("after_cancel from worker")
        return original_cancel(self, *args, **kwargs)

    class CheckedTk(original_root):
        def destroy(self):
            if threading.get_ident() != main_thread:
                violations.append("destroy from worker")
            pending = self.tk.call("after", "info")
            if pending:
                violations.append(f"pending timers at destroy: {pending}")
            return super().destroy()

        def report_callback_exception(self, exc, value, tb):
            violations.append(
                "callback exception: " + "".join(traceback.format_exception(exc, value, tb))
            )

    def message(*args, **kwargs):
        if threading.get_ident() != main_thread:
            violations.append("messagebox from worker")
        callbacks.append(args)
        return True

    tk.Misc.after = checked_after
    tk.Misc.after_cancel = checked_cancel
    tk.Tk = CheckedTk
    messagebox.showinfo = message
    messagebox.showerror = message
    messagebox.showwarning = message
    messagebox.askretrycancel = message

    fake_env = types.ModuleType("engine.env_setup")
    engine.env_setup = fake_env
    sys.modules["engine.env_setup"] = fake_env
    fake_settings = types.ModuleType("engine.gui.env_settings")
    fake_settings.PACKAGE_PIP_SPEC = {}
    sys.modules["engine.gui.env_settings"] = fake_settings
    install_lock.INSTALL_LOCK = install_lock.InstallLock(str(Path(temp_dir) / "lock"))

    tree = ast.parse((ROOT / "gui.py").read_text(encoding="utf-8"))
    names = {
        "_with_tk_cleanup",
        "_destroy_progress_window",
        "_show_startup_recovery_window_impl",
        "_show_startup_install_window_impl",
        "_run_scan_with_splash_impl",
        "_show_startup_recovery_window",
        "_show_startup_install_window",
        "_run_scan_with_splash",
    }
    functions = [
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    namespace = {
        "threading": threading,
        "traceback": traceback,
        "os": os,
        "BASE_DIR": temp_dir,
        "_log_startup_error": lambda error: None,
        "show_startup_error": lambda *args: message(*args),
    }
    exec(
        compile(
            ast.fix_missing_locations(ast.Module(body=functions, type_ignores=[])), "gui.py", "exec"
        ),
        namespace,
    )
    scan = namespace["_run_scan_with_splash"]

    def diagnosis():
        assert threading.get_ident() != main_thread
        gc.collect()
        time.sleep(0.055)  # ensures at least one pulse timer fires
        return {"ok": True}

    for _ in range(20):
        assert scan(diagnosis) == {"ok": True}

    calls = []

    def failed_diagnosis():
        calls.append(1)
        gc.collect()
        raise ValueError("synthetic scan failure")

    try:
        scan(failed_diagnosis)
        raise AssertionError("diagnosis failure was swallowed")
    except ValueError as exc:
        assert str(exc) == "synthetic scan failure" and len(calls) == 1

    def successful_install(progress_cb, **kwargs):
        assert threading.get_ident() != main_thread
        gc.collect()
        for i in range(120):
            progress_cb(f"download {i}%")
        time.sleep(0.05)
        return {"installed": True}

    first_run.install_first_environment = successful_install
    from engine.env_core import rvc_setup

    rvc_setup.install_rvc = successful_install
    fake_env.install_torch = successful_install
    recovery = namespace["_show_startup_recovery_window"]
    install = namespace["_show_startup_install_window"]
    for _ in range(3):
        assert recovery(["base"], initial_install=True)["ok"]
        assert recovery(["rvc-python"], rvc_install=True)["ok"]
        install("cpu")
        assert scan(diagnosis)["ok"]

    # The RVC cancel button must reach the live installer and close only after
    # it has stopped; the main thread continues to own all Tk operations.
    def cancellable_install(progress_cb, *, cancel_event, **kwargs):
        progress_cb("Установка RVC работает")
        if not cancel_event.wait(5):
            raise AssertionError("cancel button did not signal installer")
        raise InterruptedError("cancelled")

    rvc_setup.install_rvc = cancellable_install

    class CancellingTk(CheckedTk):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.after(200, self.click_cancel)

        def click_cancel(self):
            def walk(widget):
                for child in widget.winfo_children():
                    if isinstance(child, tk.Button) and child.cget("text") == "Отмена":
                        child.invoke()
                        return True
                    if walk(child):
                        return True
                return False

            if not walk(self):
                violations.append("RVC cancel button not found")

    tk.Tk = CancellingTk
    result = recovery(["rvc-python"], rvc_install=True)
    assert result.get("cancelled") and not result["ok"]
    assert not install_lock.INSTALL_LOCK.running
    tk.Tk = CheckedTk

    def failed_install(progress_cb, **kwargs):
        raise RuntimeError("synthetic install failure")

    first_run.install_first_environment = failed_install
    outcome = recovery(["base"], initial_install=True)
    assert not outcome["ok"] and outcome["reported"] and "synthetic" in outcome["error"]
    fake_env.install_torch = failed_install
    install("cpu")

    attempts = []

    def ffmpeg(progress_cb, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("synthetic network interruption")
        progress_cb("FFmpeg: 5 / 10 байт (0.0 / 0.0 МиБ; 1.25 МиБ/с; осталось примерно 2 с)")
        return True

    ffmpeg_setup.install_ffmpeg = ffmpeg
    assert recovery(["ffmpeg"], ffmpeg_install=True)["ok"] and len(attempts) == 2

    # A later root makes stale Tcl callbacks from earlier roots observable.
    last = tk.Tk()
    last.after(100, last.quit)
    last.mainloop()
    last.destroy()
    assert callbacks
    assert (10, 5) in determinate, determinate
    assert not violations, violations
    print("STARTUP_TK_OK")


if __name__ == "__main__":
    _windows_child(sys.argv[1])
