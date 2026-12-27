"""The original icon must remain shipped, usable by Tk and embedded in the launcher."""

import hashlib
import os
import struct
from pathlib import Path

import pytest

from engine.paths import ICON_PATH
from tools.rebuild_release_files import included

ROOT = Path(__file__).resolve().parents[1]
HISTORICAL_SHA256 = "3a1b62af938b5e58673962e5fbc6e81469db6b83fe4b19cb42d5607e44cdc4dc"


def test_historical_icon_is_present_and_in_release_payload():
    path = Path(ICON_PATH)
    assert path == ROOT / "icon.ico"
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == HISTORICAL_SHA256
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, 1)
    width, height, _, _, _, _, size, offset = struct.unpack_from("<BBBBHHII", data, 6)
    assert (width or 256, height or 256) == (256, 256)
    assert size > 0 and offset + size <= len(data)
    assert included("icon.ico")


def test_launcher_contains_original_icon_image_as_resource():
    icon = Path(ICON_PATH).read_bytes()
    _, _, _, _, _, _, size, offset = struct.unpack_from("<BBBBHHII", icon, 6)
    exe = (ROOT / "XTTS Studio.exe").read_bytes()
    assert exe[:2] == b"MZ"
    pe = struct.unpack_from("<I", exe, 0x3C)[0]
    assert exe[pe : pe + 4] == b"PE\0\0"
    assert struct.unpack_from("<H", exe, pe + 24)[0] == 0x20B  # PE32+
    resource_rva, resource_size = struct.unpack_from("<II", exe, pe + 24 + 112 + 2 * 8)
    assert resource_rva and resource_size
    assert icon[offset : offset + size] in exe


@pytest.mark.skipif(os.name != "nt", reason="requires Windows Tk and shell")
def test_windows_loads_original_icon_for_windows_and_launcher():
    import ctypes
    import tkinter as tk
    from ctypes import wintypes

    large, small = wintypes.HICON(), wintypes.HICON()
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ExtractIconExW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        ctypes.POINTER(wintypes.HICON),
        ctypes.POINTER(wintypes.HICON),
        wintypes.UINT,
    ]
    shell.ExtractIconExW.restype = wintypes.UINT
    assert (
        shell.ExtractIconExW(
            str(ROOT / "XTTS Studio.exe"), 0, ctypes.byref(large), ctypes.byref(small), 1
        )
        >= 1
    )
    assert large.value and small.value
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon(large)
    user32.DestroyIcon(small)

    # Tk on Windows returns an empty string when querying iconbitmap even
    # after success; inspect the real native window icon instead.
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t

    def icons(window):
        window.update()
        hwnd = user32.GetParent(window.winfo_id())
        assert hwnd
        return tuple(user32.SendMessageW(hwnd, 0x007F, kind, 0) for kind in (0, 1))

    root = tk.Tk()
    try:
        before = icons(root)
        # Same call as the main window, including default for child windows.
        root.iconbitmap(default=ICON_PATH)
        root.iconbitmap(ICON_PATH)
        after = icons(root)
        assert any(after) and after != before, (before, after)
        child = tk.Toplevel(root)
        child.iconbitmap(ICON_PATH)
        child.update()
        assert any(icons(child))
        child.destroy()
    finally:
        root.destroy()
