"""Opt-in console diagnostics. No Tk calls and no speech text or model contents."""

import re
import sys
import traceback
from datetime import datetime


def enabled():
    try:
        from engine.gui.theme_manager import get_diagnostics_enabled

        return get_diagnostics_enabled()
    except Exception:
        return False


def _redact_url_queries(text):
    # Errors from network libraries can contain signed URLs and access tokens.
    text = re.sub(r"(https?://)[^/\s@]+@", r"\1[redacted]@", text)
    return re.sub(r"(https?://[^\s?#]+)[?#][^\s]*", r"\1?[redacted]", text)


def emit(stage, detail="", *, error=None, stream=None):
    if not enabled():
        return
    try:
        stamp = datetime.now().strftime("%H:%M:%S")
        message = f"[Диагностика {stamp}] {stage}: {detail}\n"
        if error is not None:
            message += "".join(traceback.format_exception(type(error), error, error.__traceback__))
        target = stream if stream is not None else sys.stdout
        target.write(_redact_url_queries(message))
        target.flush()
    except Exception:
        # Diagnostic failures must never interrupt the application.
        pass
