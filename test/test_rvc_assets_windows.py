"""Exercise RVC modal and worker thread ownership on actual Windows Tk."""

import os
import subprocess
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(os.name != "nt", reason="requires Windows Tk desktop")
def test_rvc_dialog_checks_downloads_and_cancels_without_deadlock():
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", __file__, "child"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
        env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    assert "RVC_ASSETS_GUI_OK" in result.stdout
    assert "Tcl_AsyncDelete" not in result.stderr
    assert "invalid command name" not in result.stderr


def child():
    import faulthandler
    import hashlib
    import tempfile
    import threading
    import time
    import tkinter as tk
    from engine.gui import rvc_assets_dialog as gui

    faulthandler.dump_traceback_later(10, repeat=True)
    root = tk.Tk()
    root.withdraw()
    # Valid pinned files are fully hashed, but never display a window or
    # repeat a consent prompt, including after a new check on later requests.
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        folder = directory / "base_model"
        folder.mkdir()
        payload = b"verified weights"
        path = folder / "test.pt"
        path.write_bytes(payload)
        original_files, original_total = gui.rvc_assets.FILES, gui.rvc_assets.TOTAL
        original_missing = gui.rvc_assets.missing_files
        original_reuse = gui.rvc_assets.reuse_shared_assets
        gui.rvc_assets.FILES = (("test.pt", len(payload), hashlib.sha256(payload).hexdigest()),)
        gui.rvc_assets.TOTAL = len(payload)
        gui.rvc_assets.package_dir = lambda: directory
        gui.rvc_assets.reuse_shared_assets = lambda *args: None
        calls = []
        gui.messagebox.askyesno = lambda *a, **k: calls.append("consent") or False
        gui.messagebox.showerror = lambda *a, **k: calls.append("error")
        original_valid = gui.rvc_assets._valid
        checksums = []

        def counting_valid(*args, **kwargs):
            checksums.append(1)
            time.sleep(0.1)
            return original_valid(*args, **kwargs)

        gui.rvc_assets._valid = counting_valid
        for _ in range(2):
            visibility = []
            reentrant = []

            def inspect_check():
                tops = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
                assert len(tops) == 1
                visibility.append(tops[0].state())
                reentrant.append(gui.ensure_rvc_assets(root))

            root.after(30, inspect_check)
            assert gui.ensure_rvc_assets(root) is True
            assert visibility == ["withdrawn"] and reentrant == [False]
        assert len(checksums) == 2 and not calls
        # Same-size corruption cannot bypass SHA-256 or trigger a silent download.
        path.write_bytes(b"x" * len(payload))
        assert gui.ensure_rvc_assets(root) is False
        assert calls == ["consent"]
        gui.rvc_assets._valid = original_valid
        gui.rvc_assets.FILES, gui.rvc_assets.TOTAL = original_files, original_total
        gui.rvc_assets.missing_files = original_missing
        gui.rvc_assets.reuse_shared_assets = original_reuse

    gui.rvc_assets.package_dir = lambda: Path(".")
    checks = []
    gui.messagebox.askyesno = lambda *a, **k: checks.append("consent") or True
    gui.messagebox.showerror = lambda *a, **k: checks.append("error")
    gui.rvc_assets.missing_files = lambda directory, control, callback: ["file.pt"]

    def download(directory, control, callback):
        callback(dict(stage="download", file="file.pt", overall_done=5, overall_total=10))
        control.checkpoint()

    gui.rvc_assets.prepare_assets = download
    for _ in range(5):
        assert gui.ensure_rvc_assets(root) is True
    assert checks == ["consent"] * 5

    gui.messagebox.askyesno = lambda *a, **k: False
    assert gui.ensure_rvc_assets(root) is False
    gui.messagebox.askyesno = lambda *a, **k: True
    release = threading.Event()
    finished = threading.Event()

    def slow_download(directory, control, callback):
        callback(dict(stage="download", file="file.pt", overall_done=5, overall_total=10))
        while not release.is_set():
            control.checkpoint()
            time.sleep(0.01)
        control.checkpoint()
        finished.set()

    gui.rvc_assets.prepare_assets = slow_download

    def press_pause():
        top = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        for child in top.winfo_children():
            for button in child.winfo_children():
                if isinstance(button, tk.Button) and button.cget("text") == gui.t(
                    "rvc_assets_pause"
                ):
                    button.invoke()
                    return
        raise AssertionError("pause button not found")

    def press_resume():
        assert not finished.is_set()
        top = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        for child in top.winfo_children():
            for button in child.winfo_children():
                if isinstance(button, tk.Button) and button.cget("text") == gui.t(
                    "rvc_assets_resume"
                ):
                    release.set()
                    button.invoke()
                    return
        raise AssertionError("resume button not found")

    root.after(150, press_pause)
    root.after(300, press_resume)
    assert gui.ensure_rvc_assets(root) is True
    assert finished.is_set()

    def blocking(directory, control, callback):
        while True:
            control.checkpoint()
            time.sleep(0.01)

    gui.rvc_assets.missing_files = blocking

    def cancel():
        top = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        root.tk.call("eval", top.protocol("WM_DELETE_WINDOW"))

    root.after(150, cancel)
    assert gui.ensure_rvc_assets(root) is False
    root.destroy()
    print("RVC_ASSETS_GUI_OK", flush=True)


if __name__ == "__main__":
    child()
