from typing import Any, List, Optional, Tuple
import re
import os
import sys
import time
from datetime import datetime
import unicodedata as _unicodedata
import threading as _threading
import hashlib
import torch
import gc

_device = None


def mps_available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        return bool(torch.backends.mps.is_available())
    except (AttributeError, RuntimeError):
        return False


def detect_device() -> str:
    from engine.settings_store import load_settings

    preference = load_settings().get("torch_device_preference")
    if preference == "cpu":
        return "cpu"
    if preference == "mps":
        if not mps_available():
            raise RuntimeError("Apple MPS недоступен. Выберите CPU в настройках устройства.")
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"
