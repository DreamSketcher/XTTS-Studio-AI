"""Cross-platform use of the original icon, without opening a GUI."""

import struct
import sys
from pathlib import Path
from types import SimpleNamespace

from engine.gui.window_icon import apply_main_window_icon
from tools.rebuild_release_files import included

ROOT = Path(__file__).resolve().parents[1]


def test_png_is_original_ico_image_and_is_a_release_asset():
    icon = (ROOT / "icon.ico").read_bytes()
    size, offset = struct.unpack_from("<II", icon, 14)
    assert (ROOT / "images" / "xtts-icon.png").read_bytes() == icon[offset : offset + size]
    assert included("images/xtts-icon.png")


def test_posix_sets_photo_and_keeps_reference(monkeypatch):
    calls = []
    photo = object()
    monkeypatch.setitem(sys.modules, "tkinter", SimpleNamespace(PhotoImage=lambda **kwargs: photo))
    root = SimpleNamespace(iconphoto=lambda *args: calls.append(args))
    assert apply_main_window_icon(root, ROOT, platform="linux")
    assert root._icon_photo_ref is photo
    assert calls == [(True, photo)]


def test_windows_keeps_bitmap_and_default():
    calls = []
    root = SimpleNamespace(iconbitmap=lambda *a, **kw: calls.append((a, kw)))
    assert apply_main_window_icon(root, ROOT, platform="win32")
    path = str(ROOT / "icon.ico")
    assert calls == [((), {"default": path}), ((path,), {})]


def test_missing_icon_does_not_change_window(tmp_path):
    assert not apply_main_window_icon(object(), tmp_path, platform="darwin")
    assert not apply_main_window_icon(object(), tmp_path, platform="win32")
