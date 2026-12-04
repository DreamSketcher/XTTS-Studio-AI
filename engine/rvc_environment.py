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
