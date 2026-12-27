"""Exercise real Tk model-download progress, close/cancel, and UI thread ownership."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(os.name != "nt", reason="requires Windows Tk desktop")
def test_model_progress_and_window_close_cancel_on_windows():
    try:
        result = subprocess.run(
            [sys.executable, "-X", "faulthandler", str(Path(__file__).resolve()), "child"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"},
        )
    except subprocess.TimeoutExpired as exc:
        pytest.fail(f"Child timed out; stdout={exc.stdout!r}; stderr={exc.stderr!r}")
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "ENGINE_GUI_OK" in result.stdout
    assert "invalid command name" not in result.stderr
    assert "Tcl_AsyncDelete" not in result.stderr


def child():
    import faulthandler

    faulthandler.dump_traceback_later(8, repeat=True)
    import threading
    import time
    import tkinter as tk
    from tkinter import messagebox
    from engine.gui import engine_download as gui

    main_thread = threading.get_ident()
    violations, values, results = [], [], []
    orig_after, orig_set = tk.Misc.after, tk.StringVar.set

    def checked_after(self, *args, **kwargs):
        if threading.get_ident() != main_thread:
            violations.append("after from worker")
        return orig_after(self, *args, **kwargs)

    def checked_set(self, value):
        if threading.get_ident() != main_thread:
            violations.append("StringVar.set from worker")
        values.append(str(value))
        return orig_set(self, value)

    tk.Misc.after, tk.StringVar.set = checked_after, checked_set
    messagebox.showinfo = lambda *args, **kwargs: results.append(args)
    messagebox.showerror = lambda *args, **kwargs: results.append(args)
    print("CHILD: creating root", flush=True)
    root = tk.Tk()
    root.withdraw()

    def fake_download(progress_cb, cancelled_cb):
        progress_cb({"stage": "saved", "overall_done": 10000000, "overall_total": 20000000})
        progress_cb(
            {
                "stage": "resume",
                "file": "model.pth",
                "file_done": 10000000,
                "file_index": 1,
                "file_count": 1,
                "overall_done": 10000000,
                "overall_total": 20000000,
            }
        )
        limit = time.monotonic() + 10
        while time.monotonic() < limit:
            if cancelled_cb():
                return {"cancelled": True, "ok": False}
            time.sleep(0.01)
        raise RuntimeError("cancel was not delivered")

    gui.xtts_engine.download_engine = fake_download
    print("CHILD: creating progress", flush=True)
    for attempt in range(5):
        gui._run_download(root, on_closed=root.quit)
        print(f"CHILD: progress created {attempt}", flush=True)
        top = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))

        def close():
            root.tk.call("eval", top.protocol("WM_DELETE_WINDOW"))

        root.after(250, close)
        timeout = root.after(5000, root.quit)
        print("CHILD: mainloop", flush=True)
        root.mainloop()
        root.after_cancel(timeout)
        print("CHILD: mainloop exited", flush=True)
    root.destroy()
    assert any("продолжение" in v.lower() and "model.pth" in v for v in values), values
    assert any("50%" in v for v in values), values
    assert results and "отмен" in results[0][0].lower(), results
    assert not violations, violations
    print("ENGINE_GUI_OK")


if __name__ == "__main__":
    child()
