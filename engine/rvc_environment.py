"""Paths and selection for the optional, process-isolated RVC package stack."""

import os
import sys
from pathlib import Path

from engine.paths import BASE_DIR
from engine.settings_store import load_settings

RVC_HOME = Path(BASE_DIR) / "python" / "rvc_env"
RVC_SITE = RVC_HOME / "Lib" / "site-packages"
RVC_ASSETS = RVC_HOME / "assets"

# Embedded Python may have explicit site-packages entries in python._pth even
# under -I -S. Strip those before inserting the one selected RVC stack.
ISOLATION_BOOTSTRAP = (
    "import os,sys; "
    "[stream.reconfigure(encoding='utf-8',errors='backslashreplace') "
    "for stream in (sys.stdout,sys.stderr) if stream is not None and hasattr(stream,'reconfigure')]; "
    "sys.path[:]=[p for p in sys.path if not any(part.lower() in ('site-packages','dist-packages') "
    "for part in os.path.normpath(p).replace(chr(92),'/').split('/'))]; "
)


def mode():
    return "isolated" if load_settings().get("rvc_runtime_mode") == "isolated" else "shared"


def is_worker():
    return os.environ.get("XTTS_RVC_ISOLATED_WORKER") == "1"


def worker_command(site=None):
    """Use bundled Python but not the application's environment or user site."""
    script = ISOLATION_BOOTSTRAP + (
        "import runpy; "
        "sys.path.insert(0,sys.argv.pop(1)); "
        "sys.path.insert(1,sys.argv.pop(1)); "
        "runpy.run_module('engine.rvc_worker',run_name='__main__')"
    )
    return [sys.executable, "-I", "-S", "-u", "-c", script, str(site or RVC_SITE), BASE_DIR]


def worker_env():
    env = dict(os.environ, PYTHONIOENCODING="utf-8", XTTS_RVC_ISOLATED_WORKER="1")
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    return env


def update_selected_diagnostic(results):
    """Do not report the unrelated shared RVC status when isolation is selected."""
    if mode() != "isolated" or not isinstance(results, dict) or "error" in results:
        return results
    from engine.rvc_isolated_install import isolated_status

    result = dict(results)
    if not (RVC_SITE / "rvc_python" / "infer.py").is_file():
        result["rvc_python"] = "No module named rvc_python (отдельное окружение)"
    else:
        status = isolated_status()
        result["rvc_python"] = (
            True if status.get("installed") else (status.get("error") or "RVC недоступен")
        )
    return result
