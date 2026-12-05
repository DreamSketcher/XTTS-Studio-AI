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
    if sys.platform == "darwin":
        # Exercise the actual preference controls without persisting settings
        # or restarting the CI process.
        import engine.settings_store as store
        import engine.tts.device as device
        from i18n import t

        saved, restarted, errors = [], [], []
        store.load_settings = lambda: {"torch_device_preference": "cpu"}
        store.save_settings = lambda settings: saved.append(dict(settings)) or True
        main_window.updater.restart = lambda: restarted.append(True)
        env_settings = main_window.env_settings
        env_settings.mb.showerror = lambda *args, **kwargs: errors.append(args)
        original_available = device.mps_available
        device.mps_available = lambda: False
        env_settings.mb.askyesno = lambda *args, **kwargs: True
        window = env_settings.EnvSettingsWindow(root)
        root.update()
        try:
            assert t("opt_pref_mps") in window.seg_pref.cget("values")
            window.seg_pref._command(t("opt_pref_mps"))
            assert errors and not saved and not restarted
            device.mps_available = lambda: True
            env_settings.mb.askyesno = lambda *args, **kwargs: False
            window.seg_pref._command(t("opt_pref_mps"))
            assert not saved and not restarted
            env_settings.mb.askyesno = lambda *args, **kwargs: True
            window.seg_pref._command(t("opt_pref_mps"))
            assert saved[-1]["torch_device_preference"] == "mps" and restarted == [True]
            print("MACOS_MPS_SETTINGS_GUI_OK", flush=True)
        finally:
            device.mps_available = original_available
            window.destroy()
finally:
    if main_window.task_manager is not None:
        main_window.task_manager.stop()
    if root is not None:
        root.destroy()
    sys.stdout, sys.stderr = out, err
print("POSIX_REAL_GUI_OK", flush=True)
