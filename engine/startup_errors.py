"""Last-resort startup diagnostics; uses only Python's standard library."""

import datetime
import os
import sys
import traceback
from pathlib import Path


def write_startup_error(base_dir, detail):
    """Append locally, returning the actual log path or None if it is unwritable."""
    try:
        folder = Path(base_dir) / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "startup_recovery_error.log"
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"[{datetime.datetime.now().isoformat(timespec='seconds')}]\n{detail}\n\n")
        return str(path)
    except (OSError, ValueError):
        return None


def show_startup_error(message, title="XTTS Studio — ошибка запуска"):
    """Display a dialog even when Tk is unavailable, then fall back to stderr."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        try:
            root.withdraw()
            messagebox.showerror(title, message, parent=root)
        finally:
            root.destroy()
        return True
    except Exception:
        if os.name == "nt":
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
                return True
            except Exception:
                pass
        try:
            print(f"{title}: {message}", file=sys.stderr)
        except Exception:
            pass
        return False


def report_unhandled(base_dir, exc_type, exc_value, exc_tb):
    """Log and display an uncaught exception without blocking on hidden stdin."""
    detail = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    log = write_startup_error(base_dir, detail)
    location = (
        f"Подробный журнал: {log}"
        if log
        else "Не удалось записать журнал; проверьте права и свободное место."
    )
    show_startup_error(
        f"Приложение остановилось из-за непредвиденной ошибки:\n"
        f"{exc_type.__name__}: {exc_value}\n\n{location}"
    )
    try:
        print(detail, file=sys.stderr)
    except Exception:
        pass
