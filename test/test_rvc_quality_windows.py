"""Windows Tk regression: A/B buttons use matching source and forward settings."""

import os
import subprocess
import sys
import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows Tk GUI test")
def test_quality_window_ab_and_advanced_options(tmp_path):
    script = r"""
import os, sys, types, shutil
import numpy as np, soundfile as sf
import customtkinter as ctk
import tkinter as tk
from engine.gui import presets, player
from engine import rvc_catalog
root = ctk.CTk(); root.withdraw()
folder = sys.argv[1]
models = os.path.join(folder, 'models'); os.makedirs(models)
open(os.path.join(models, 'voice.pth'), 'wb').write(b'fixture')
ref = os.path.join(folder, 'reference.wav')
sf.write(ref, np.sin(np.arange(24000*8)*.03).astype('float32')*.2, 24000)
rvc_catalog.RVC_MODELS_DIR = models
rvc_catalog.RVC_PARAMETER_PREVIEW_CACHE_DIR = os.path.join(folder, 'cache')
player.ref_var = tk.StringVar(root, value=ref); player.clean_path = lambda x: x
state = {'paths': [], 'cb': None, 'calls': []}
def play(path, on_state_change=None):
    state['paths'].append(path); state['cb'] = on_state_change
    if on_state_change: on_state_change(True)
    return True
def stop():
    if state['cb']: state['cb'](False)
player.play_rvc_preview = play; player.stop_rvc_preview = stop
fake_tts = types.ModuleType('engine.tts')
def convert(**kwargs):
    state['calls'].append(kwargs)
    shutil.copyfile(kwargs['input_path'], kwargs['output_path'])
fake_tts.get_rvc_processor = lambda: types.SimpleNamespace(run_inference_via_lib=convert)
sys.modules['engine.tts'] = fake_tts
presets.root = root; presets.use_gpt = tk.BooleanVar(root, value=False); presets.save_settings = lambda *a: None
params = presets.build_quality_params()['Высокое качество']
params['rvc_enable'].set(True); params['rvc_model'].set('voice')
params['rvc_protect'].set(.12); params['rvc_rms_mix_rate'].set(.7); params['rvc_filter_radius'].set(1)
presets.open_quality_settings('Высокое качество')
def find(w, label):
    for ch in w.winfo_children():
        if isinstance(ch, presets.CompatCTkButton):
            try:
                if ch.cget('text') == label: return ch
            except Exception: pass
        result = find(ch, label)
        if result: return result
    return None
A = find(root, 'A'); B = find(root, 'B')
assert A is not None and B is not None, 'A/B controls missing'
errors = []
def run_a():
    try:
        A.invoke()
        root.after(300, run_b)
    except Exception as exc:
        errors.append(repr(exc)); root.quit()
def run_b():
    try:
        assert len(state['paths']) == 1, state
        B.invoke()
        root.after(100, poll)
    except Exception as exc:
        errors.append(repr(exc)); root.quit()
def poll():
    try:
        if len(state['paths']) < 2:
            root.after(100, poll); return
        assert len(state['calls']) == 1, state
        call = state['calls'][0]
        assert (call['protect'], call['rms_mix_rate'], call['filter_radius']) == (.12, .7, 1), call
        a, ar = sf.read(state['paths'][0]); b, br = sf.read(state['paths'][1])
        assert ar == br == 24000 and len(a) == len(b) == 24000*6
        assert np.array_equal(a, b)
        root.quit()
    except Exception as exc:
        errors.append(repr(exc)); root.quit()
root.after(100, run_a)
root.after(12000, lambda: (errors.append('timeout'), root.quit()))
root.mainloop(); root.destroy()
assert not errors, errors
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=dict(os.environ, PYTHONUTF8="1"),
        timeout=25,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
