"""Use the same historical icon for the main window on all platforms."""

import os
import sys


def apply_main_window_icon(root, base_dir, *, platform=None):
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        path = os.path.join(str(base_dir), "icon.ico")
        if not os.path.isfile(path):
            return False
        root.iconbitmap(default=path)
        root.iconbitmap(path)
        return True

    path = os.path.join(str(base_dir), "images", "xtts-icon.png")
    if not os.path.isfile(path):
        return False
    import tkinter as tk

    photo = tk.PhotoImage(master=root, file=path)
    root.iconphoto(True, photo)
    root._icon_photo_ref = photo  # Tk needs a live reference to the image.
    return True
