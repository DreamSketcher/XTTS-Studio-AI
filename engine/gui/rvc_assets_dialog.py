"""Responsive, consented RVC auxiliary-weight preparation dialog."""

import contextlib
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from engine import rvc_assets
from engine.resumable_download import DownloadControl
from i18n import t
from engine.diagnostics import emit as diagnostic_emit


def _worker(events, control, directory, operation, trace_id=""):
    # No Tk objects in this thread: their finalizers must run on the UI thread.
    try:
        diagnostic_emit(
            "RVC assets operation",
            f"id={trace_id}; operation={operation}; directory={str(directory)!r}",
        )

        def progress(event):
            if event.get("stage") not in ("download", "replay"):
                diagnostic_emit("RVC assets progress", f"id={trace_id}; {event!r}")
            events.put(("progress", event))

        if operation == "check":
            rvc_assets.reuse_shared_assets(directory, control, progress)
            result = rvc_assets.missing_files(directory, control, progress)
        else:
            rvc_assets.prepare_assets(directory, control, progress)
            result = []
        diagnostic_emit(
            "RVC assets operation complete",
            f"id={trace_id}; operation={operation}; missing={result!r}",
        )
        events.put(("done", (operation, result, None)))
    except Exception as exc:
        diagnostic_emit(
            "RVC assets operation failed", f"id={trace_id}; operation={operation}", error=exc
        )
        events.put(("done", (operation, None, exc)))


_preflight_lock = threading.Lock()


def ensure_rvc_assets(parent, *, trace_id=""):
    # wait_window runs a nested Tk event loop. Guard against a second click
    # starting another generation while the silent verification is in flight.
    if not _preflight_lock.acquire(blocking=False):
        diagnostic_emit("RVC assets preflight already running", f"id={trace_id}")
        return False
    try:
        return _ensure_rvc_assets(parent, trace_id=trace_id)
    finally:
        _preflight_lock.release()


def _ensure_rvc_assets(parent, *, trace_id=""):
    try:
        directory = rvc_assets.package_dir()
    except Exception as error:
        messagebox.showerror(t("rvc_assets_title"), str(error), parent=parent)
        return False
    # Verify in a worker without showing a modal window on every generation.
    # Only show the dialog if the files need consented repair/download.
    win = tk.Toplevel(parent)
    win.withdraw()
    win.title(t("rvc_assets_title"))
    win.geometry("620x220")
    win.transient(parent)
    previous_grab = None
    try:
        old_cursor = parent.cget("cursor")
        parent.configure(cursor="watch")
    except (tk.TclError, AttributeError, KeyError, ValueError):
        old_cursor = None
    tk.Label(win, text=t("rvc_assets_title"), font=("Segoe UI", 13, "bold")).pack(pady=(16, 8))
    label = tk.Label(win, text=t("rvc_assets_check"), wraplength=580)
    label.pack(padx=15, fill="x")
    bar = ttk.Progressbar(win, maximum=100, length=560)
    bar.pack(pady=12)
    details = tk.Label(win, text="")
    details.pack()
    buttons = tk.Frame(win)
    buttons.pack(pady=12)
    control = DownloadControl()
    events = queue.SimpleQueue()
    state = {"worker": None, "result": False, "cancel": False, "paused": False, "done": None}

    def toggle():
        if state["paused"]:
            control.resume()
            state["paused"] = False
            pause.configure(text=t("rvc_assets_pause"))
        else:
            control.pause()
            state["paused"] = True
            pause.configure(text=t("rvc_assets_resume"))
            label.configure(text=t("rvc_assets_pausing"))

    def cancel():
        state["cancel"] = True
        control.cancel()
        pause.configure(state="disabled")
        cancel_button.configure(state="disabled", text=t("engine_dl_cancel_requested"))

    pause = tk.Button(buttons, text=t("rvc_assets_pause"), command=toggle)
    pause.pack(side="left", padx=6)
    cancel_button = tk.Button(buttons, text=t("engine_dl_cancel"), command=cancel)
    cancel_button.pack(side="left", padx=6)
    win.protocol("WM_DELETE_WINDOW", cancel)

    def on_destroy(event):
        if event.widget is win:
            control.cancel()

    win.bind("<Destroy>", on_destroy, add="+")

    def launch(operation):
        state["done"] = None
        state["worker"] = threading.Thread(
            target=_worker, args=(events, control, directory, operation, trace_id), daemon=True
        )
        state["worker"].start()

    def close():
        with contextlib.suppress(tk.TclError):
            win.grab_release()
            win.destroy()
            if previous_grab and previous_grab.winfo_exists():
                previous_grab.grab_set()

    def poll():
        for _ in range(64):
            try:
                kind, value = events.get_nowait()
            except queue.Empty:
                break
            if kind == "done":
                state["done"] = value
            elif not state["paused"] and not state["cancel"]:
                name = value.get("file", "")
                stage = value.get("stage")
                if stage in ("verify", "reuse_check"):
                    label.configure(text=t("rvc_assets_verifying", name))
                elif stage in ("start", "resume", "download"):
                    label.configure(text=t("rvc_assets_downloading", name))
                if stage == "replay":
                    label.configure(
                        text=t(
                            "rvc_assets_replay",
                            name,
                            value["replay_done"] / 1048576,
                            value["replay_total"] / 1048576,
                        )
                    )
                total = value.get("overall_total", rvc_assets.TOTAL)
                done = value.get("overall_done", 0)
                bar["value"] = done * 100 / total
                details.configure(
                    text=t(
                        "rvc_assets_progress", done / 1048576, total / 1048576, done * 100 / total
                    )
                )
        worker = state["worker"]
        if state["done"] is not None and not worker.is_alive():
            worker.join()
            operation, result, error = state["done"]
            if state["cancel"]:
                close()
            elif error:
                messagebox.showerror(t("rvc_assets_title"), str(error), parent=parent)
                close()
            elif operation == "check" and result:
                nonlocal previous_grab
                previous_grab = win.grab_current()
                win.deiconify()
                win.grab_set()
                consent = messagebox.askyesno(
                    t("rvc_assets_title"), t("rvc_assets_consent", ", ".join(result)), parent=win
                )
                diagnostic_emit(
                    "RVC assets consent", f"id={trace_id}; accepted={consent}; missing={result!r}"
                )
                if consent:
                    launch("download")
                    win.after(30, poll)
                else:
                    close()
            else:
                state["result"] = True
                close()
        else:
            win.after(30, poll)

    launch("check")
    win.after(30, poll)
    try:
        parent.wait_window(win)
    finally:
        control.cancel()
        if old_cursor is not None:
            with contextlib.suppress(tk.TclError):
                parent.configure(cursor=old_cursor)
    return state["result"]
