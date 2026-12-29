"""Fast RVC selection preflight shared by interactive and batch generation."""

import os
import sys
from tkinter import messagebox

from engine.paths import BASE_DIR
from engine.rvc_pipeline import (
    RVCDependencyError,
    RVCSelectionError,
    validate_rvc_runtime,
    validate_rvc_selection,
)
from i18n import t
from engine.diagnostics import emit as diagnostic_emit


def confirm_rvc_selection(params, parent, *, models_dir=None, trace_id=""):
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else BASE_DIR
    try:
        validate_rvc_selection(params, models_dir or os.path.join(base, "models", "rvc"))
        validate_rvc_runtime(params)
    except RVCDependencyError as exc:
        diagnostic_emit("RVC runtime unavailable", str(exc), error=exc)
        if messagebox.askyesno(
            t("dlg_rvc_runtime_title"), t("dlg_rvc_runtime_install"), parent=parent
        ):
            from engine.gui.rvc_install_prompt import request_rvc_install_restart

            request_rvc_install_restart(parent)
        return False
    except RVCSelectionError as exc:
        diagnostic_emit("RVC preflight rejected", f"reason={exc.reason}", error=exc)
        if exc.reason == "missing":
            text = t("dlg_rvc_missing", exc.model_path)
        else:
            text = t("dlg_rvc_selection")
        messagebox.showerror(t("dlg_rvc_title"), text, parent=parent)
        return False
    if params and params.get("rvc_enable"):
        from engine.gui.rvc_assets_dialog import ensure_rvc_assets

        if trace_id:
            return ensure_rvc_assets(parent, trace_id=trace_id)
        return ensure_rvc_assets(parent)
    return True
