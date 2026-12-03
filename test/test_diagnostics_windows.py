"""Exercise the real Windows theme switch and the embedded Tk console in a child process."""

import os
import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Tk GUI regression")
def test_theme_switch_and_worker_trace_reach_left_console(tmp_path):
    script = r"""
import os, sys, threading, tkinter as tk
from engine import diagnostics
from engine.gui import theme_manager as tm, console, rvc_validation
from engine.gui.chat_window import theme_settings
from i18n import t

tm.THEME_FILE = os.path.join(sys.argv[1], 'theme.json')
rvc_validation.BASE_DIR = sys.argv[1]
rvc_validation.messagebox.showerror = lambda *args, **kwargs: None
root = tk.Tk()
root.withdraw()
text = tk.Text(root)
redirect = console.ConsoleRedirect()
redirect.attach(text)
console.console_visible = tk.BooleanVar(root, False)
console.toggle_console = lambda: console.console_visible.set(True)
old_stdout = sys.stdout
sys.stdout = redirect
try:
    theme_settings.open_theme_customizer(root)
    window = theme_settings._THEME_CUSTOMIZER_WIN['win']
    def find(widget):
        for child in widget.winfo_children():
            try:
                if child.cget('text') == t('diagnostics_toggle'):
                    return child
            except Exception:
                pass
            found = find(child)
            if found:
                return found
        return None
    switch = find(window)
    assert switch is not None, 'diagnostics switch missing'
    if hasattr(switch, 'toggle'):
        switch.toggle()
    else:
        switch.invoke()
    assert tm.get_diagnostics_enabled()
    assert console.console_visible.get(), 'closed console was not opened'
    assert not rvc_validation.confirm_rvc_selection({'rvc_enable': True, 'rvc_model': 'NatanaelCano'}, root)
    thread = threading.Thread(target=lambda: diagnostics.emit('worker-test', 'worker-output'))
    thread.start(); thread.join()
    redirect._drain_queue()
    content = text.get('1.0', 'end-1c')
    assert 'RVC preflight' in content and 'NatanaelCano.pth' in content, content
    assert 'Traceback' in content and 'worker-output' in content, content
    if hasattr(switch, 'toggle'):
        switch.toggle()
    else:
        switch.invoke()
    assert not tm.get_diagnostics_enabled()
    redirect._drain_queue()
    before = text.get('1.0', 'end-1c')
    diagnostics.emit('disabled-test', 'SHOULD_NOT_APPEAR')
    redirect._drain_queue()
    assert text.get('1.0', 'end-1c') == before
finally:
    sys.stdout = old_stdout
    root.destroy()
"""
    env = dict(os.environ, PYTHONUTF8="1")
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        env=env,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
