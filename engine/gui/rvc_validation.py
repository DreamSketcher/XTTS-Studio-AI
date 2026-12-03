"""Fast RVC selection preflight shared by interactive and batch generation."""

import os
import sys
from tkinter import messagebox

from engine.paths import BASE_DIR
from engine.rvc_pipeline import RVCSelectionError, validate_rvc_selection
from i18n import t


def confirm_rvc_selection(params, parent):
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else BASE_DIR
    try:
        validate_rvc_selection(params, os.path.join(base, "models", "rvc"))
    except RVCSelectionError as exc:
        if exc.reason == "missing":
            text = t("dlg_rvc_missing", exc.model_path)
        else:
            text = t("dlg_rvc_selection")
        messagebox.showerror(t("dlg_rvc_title"), text, parent=parent)
        return False
    return True
