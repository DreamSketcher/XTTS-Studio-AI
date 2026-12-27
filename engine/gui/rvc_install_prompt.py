"""Schedule consented RVC installation before loaded native DLLs can be locked."""

from tkinter import messagebox

from engine.settings_store import load_settings, save_settings
from i18n import t


def choose_rvc_runtime(parent):
    """Yes: isolated stack; No: shared stack; Cancel: no changes."""
    choice = messagebox.askyesnocancel(t("rvc_mode_title"), t("rvc_mode_choice"), parent=parent)
    return None if choice is None else ("isolated" if choice else "shared")


def request_rvc_install_restart(parent, *, force_repair=False, runtime_mode=None):
    runtime_mode = runtime_mode or choose_rvc_runtime(parent)
    if runtime_mode is None:
        return False
    if runtime_mode not in ("shared", "isolated"):
        raise ValueError("Invalid RVC runtime mode")
    settings = load_settings()
    settings["install_rvc_on_startup"] = True
    settings["install_rvc_mode"] = runtime_mode
    if force_repair:
        settings["repair_rvc_on_startup"] = True
    else:
        settings.pop("repair_rvc_on_startup", None)
    if not save_settings(settings):
        messagebox.showerror(
            t("dlg_rvc_runtime_title"), t("dlg_rvc_schedule_failed"), parent=parent
        )
        return False
    try:
        from engine.updater import restart

        restart()
    except Exception as error:
        settings["install_rvc_on_startup"] = False
        settings.pop("repair_rvc_on_startup", None)
        settings.pop("install_rvc_mode", None)
        save_settings(settings)
        messagebox.showerror(
            t("dlg_rvc_runtime_title"), t("dlg_rvc_restart_failed", str(error)), parent=parent
        )
        return False
    return True
