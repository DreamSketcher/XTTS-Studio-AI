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
from engine.gui import rvc_validation
checks = []
def confirm(p, parent, *, models_dir, trace_id):
    assert p['rvc_model'] == 'voice' and models_dir == models and trace_id
    checks.append(trace_id)
    if len(checks) == 1: return False
    if len(checks) == 2: params['rvc_pitch_shift'].set(2)
    return True
rvc_validation.confirm_rvc_selection = confirm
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
        B.invoke()  # declined preflight: conversion must not start
        assert len(checks) == 1 and not state['calls']
        B.invoke()  # selected settings change during the modal preflight
        assert len(checks) == 2 and not state['calls']
        params['rvc_pitch_shift'].set(0)
        B.invoke()
        assert len(checks) == 3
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


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows Tk GUI test")
def test_preview_missing_auxiliary_weights_prompts_and_continues(tmp_path):
    script = r"""
import os, sys, types, shutil, hashlib
from pathlib import Path
import numpy as np, soundfile as sf
import tkinter as tk
import customtkinter as ctk
from engine import rvc_assets, rvc_catalog
from engine.gui import presets, player, rvc_validation, rvc_assets_dialog
root = ctk.CTk(); root.withdraw()
folder = Path(sys.argv[1]); models = folder / 'models'; models.mkdir()
(models / 'voice.pth').write_bytes(b'synthetic checkpoint')
ref = folder / 'reference.wav'; sf.write(ref, np.zeros(16000, dtype='float32'), 16000)
assets = folder / 'auxiliary'; data = b'verified fixture'
rvc_catalog.RVC_MODELS_DIR = str(models)
rvc_catalog._constants.RVC_PARAMETER_PREVIEW_CACHE_DIR = str(folder / 'cache')
rvc_assets.package_dir = lambda: assets
rvc_assets.FILES = (('fixture.pt', len(data), hashlib.sha256(data).hexdigest()),)
rvc_assets.TOTAL = len(data)
rvc_assets.reuse_shared_assets = lambda *a, **kw: None
rvc_validation.validate_rvc_runtime = lambda params: None
state = {'consents': [], 'conversions': [], 'plays': []}
def ask(*args, **kw):
    state['consents'].append(args[1])
    return len(state['consents']) > 1
def install(directory, control, progress):
    dest = directory / 'base_model'; dest.mkdir(parents=True, exist_ok=True)
    (dest / 'fixture.pt').write_bytes(data)
    progress(dict(stage='saved', file='fixture.pt', overall_done=len(data), overall_total=len(data)))
rvc_assets_dialog.messagebox.askyesno = ask
rvc_assets.prepare_assets = install
player.ref_var = tk.StringVar(root, value=str(ref)); player.clean_path = lambda x: x
player.play_rvc_preview = lambda path, on_state_change=None: state['plays'].append(path) or True
fake = types.ModuleType('engine.tts')
def convert(**kwargs):
    state['conversions'].append(kwargs); shutil.copyfile(kwargs['input_path'], kwargs['output_path'])
fake.get_rvc_processor = lambda: types.SimpleNamespace(run_inference_via_lib=convert)
sys.modules['engine.tts'] = fake
presets.root = root; presets.use_gpt = tk.BooleanVar(root, value=False); presets.save_settings = lambda *a: None
params = presets.build_quality_params()['Высокое качество']
params['rvc_enable'].set(True); params['rvc_model'].set('voice')
presets.open_quality_settings('Высокое качество')
def find(w):
    for ch in w.winfo_children():
        if isinstance(ch, presets.CompatCTkButton) and ch.cget('text') == 'B': return ch
        found = find(ch)
        if found: return found
B = find(root); assert B is not None
errors = []
def start():
    try:
        B.invoke()
        assert len(state['consents']) == 1 and not state['conversions']
        assert not (assets / 'base_model' / 'fixture.pt').exists()
        B.invoke()
        assert len(state['consents']) == 2
        assert (assets / 'base_model' / 'fixture.pt').read_bytes() == data
        root.after(100, poll)
    except Exception as exc:
        errors.append(repr(exc)); root.quit()
def poll():
    try:
        if not state['plays']: root.after(100, poll); return
        assert len(state['conversions']) == 1
        assert (models / 'voice.pth').read_bytes() == b'synthetic checkpoint'
        root.quit()
    except Exception as exc:
        errors.append(repr(exc)); root.quit()
root.after(100, start); root.after(15000, lambda: (errors.append('timeout'), root.quit()))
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
        timeout=30,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
