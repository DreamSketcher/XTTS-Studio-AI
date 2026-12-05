"""Build and close the real GUI (under Xvfb on Linux); no model, installs or audio device."""

import os
import sys

os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

from engine.gui import main_window  # noqa: E402

# Avoid an unrelated update request or XTTS model preloading in this smoke test.
main_window.env_settings._auto_check_update = lambda: None
main_window.generation.start_preload_thread = lambda: None
main_window.updater.confirm_update_success = lambda: None
out, err = sys.stdout, sys.stderr
root = None
try:
    root = main_window.create_main_window()
    root.update()
    assert root.title() == "XTTS Studio AI"
    assert root.winfo_children()
    assert getattr(root, "_icon_photo_ref", None) is not None
    assert main_window.quality_params
finally:
    if main_window.task_manager is not None:
        main_window.task_manager.stop()
    if root is not None:
        root.destroy()
    sys.stdout, sys.stderr = out, err
print("POSIX_REAL_GUI_OK", flush=True)
