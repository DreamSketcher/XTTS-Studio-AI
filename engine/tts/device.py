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


def detect_device() -> str:
    from engine.settings_store import load_settings

    if load_settings().get("torch_device_preference") == "cpu":
        return "cpu"
    return "cuda" if torch.cuda.is_available() else "cpu"
