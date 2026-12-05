"""Windows end-to-end RVC preview trace, using a synthetic model and dummy audio.

The parent runs the actual settings window, real preview handler and pygame
mixer (SDL dummy output). XTTS synthesis is NOT exercised. RVC conversion,
HuBERT/RMVPE weights and the isolated worker are real. The parent replaces
only the heavyweight XTTS torch import with a CPU stub; worker torch is real.
"""

import os
import re
import sys
import time
import threading
import subprocess
import tempfile
from pathlib import Path
from types import ModuleType, SimpleNamespace

os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

import numpy as np
import soundfile as sf
import pygame
import tkinter as tk
import customtkinter as ctk

from engine import rvc_environment, rvc_catalog
from engine.rvc_pipeline import mark_rvc_checkpoint_trusted
from engine.gui import presets, player, theme_manager, console


class Tee:
    def __init__(self, original, redirect):
        self.original = original
        self.redirect = redirect
        self.lines = []
        self.lock = threading.Lock()

    def write(self, text):
        with self.lock:
            self.lines.append(text)
            self.original.write(text)
            self.redirect.write(text)
        return len(text)

    def flush(self):
        self.original.flush()

    def getvalue(self):
        with self.lock:
            return "".join(self.lines)


def find_button(widget, label):
    for child in widget.winfo_children():
        if isinstance(child, presets.CompatCTkButton) and child.cget("text") == label:
            return child
        match = find_button(child, label)
        if match is not None:
            return match
    return None


fixture_script = r"""
import sys
sys.path.insert(0,sys.argv[1])
import torch
from rvc_python.lib.infer_pack.models import SynthesizerTrnMs768NSFsid
config=[1025,36,32,32,64,2,2,3,0,'1',[3],[[1,3,5]],[12,10,2,2],128,[24,20,4,4],1,64,48000]
torch.manual_seed(0); torch.set_num_threads(2)
model=SynthesizerTrnMs768NSFsid(*config,is_half=False)
torch.save({'config':config,'weight':model.state_dict(),'f0':1,'version':'v2'},sys.argv[2])
"""
trace_path = Path.cwd() / "rvc-preview-ci-trace.log"
with tempfile.TemporaryDirectory(prefix="rvc preview gui ", dir=Path.cwd()) as folder:
    root_dir = Path(folder)
    model_dir = root_dir / "models" / "rvc"
    model_dir.mkdir(parents=True)
    model = model_dir / "test.pth"
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            fixture_script,
            str(rvc_environment.RVC_SITE),
            str(model),
        ],
        env=rvc_environment.worker_env(),
        check=True,
        timeout=180,
    )
    mark_rvc_checkpoint_trusted(str(model), source="synthetic CI fixture")
    broken = model_dir / "broken.pth"
    broken.write_bytes(b"not a valid torch checkpoint")
    mark_rvc_checkpoint_trusted(str(broken), source="synthetic CI failure fixture")
    reference = root_dir / "reference.wav"
    samples = np.arange(16000, dtype=np.float32) / 16000
    sf.write(reference, 0.1 * np.sin(2 * np.pi * 220 * samples), 16000)

    # The preview does not use XTTS, but its real get_rvc_processor imports
    # torch while loading the module; no real model is initialized in parent.
    fake_torch = ModuleType("torch")
    fake_torch.cuda = SimpleNamespace(is_available=lambda: False)
    sys.modules["torch"] = fake_torch
    import engine.tts as tts

    tts.path = lambda *parts: str(root_dir.joinpath(*parts))
    tts.detect_device = lambda: "cpu"
    rvc_environment.mode = lambda: "isolated"
    rvc_catalog.RVC_MODELS_DIR = str(model_dir)
    rvc_catalog.RVC_PARAMETER_PREVIEW_CACHE_DIR = str(root_dir / "cache")
    rvc_catalog._constants.RVC_PARAMETER_PREVIEW_CACHE_DIR = str(root_dir / "cache")
    theme_manager.THEME_FILE = str(root_dir / "theme.json")
    assert theme_manager.set_diagnostics_enabled(True)
    pygame.mixer.init()
    window = ctk.CTk()
    window.withdraw()
    text = tk.Text(window)
    redirect = console.ConsoleRedirect()
    redirect.attach(text)
    tee = Tee(sys.stdout, redirect)
    original_stdout = sys.stdout
    sys.stdout = tee
    player.init(
        root=window,
        PYGAME_OK=True,
        ref_var=tk.StringVar(window, value=str(reference)),
        clean_path=lambda p: p,
    )
    presets.root = window
    presets.use_gpt = tk.BooleanVar(window, value=False)
    presets.save_settings = lambda *args: None
    status_messages = []
    presets.set_status = status_messages.append
    presets.build_quality_params()
    params = presets.quality_params["Высокое качество"]
    params["rvc_enable"].set(True)
    params["rvc_model"].set("test")
    params["rvc_index_rate"].set(0.0)
    presets.open_quality_settings("Высокое качество")
    button = find_button(window, "B")
    assert button is not None, "RVC B button not found"
    state = {"phase": "start", "error": None, "started": time.monotonic(), "output": None}

    def check():
        try:
            trace = tee.getvalue()
            if time.monotonic() - state["started"] > 600:
                raise TimeoutError(
                    f"UI preview timed out in phase {state['phase']}; tail={trace[-6000:]}"
                )
            if state["phase"] == "start":
                button.invoke()
                state["phase"] = "conversion"
            elif state["phase"] == "conversion":
                if "RVC preview playback failed" in trace or "RVC preview worker failed" in trace:
                    raise RuntimeError("Successful fixture failed; see trace")
                if "RVC preview playback dispatched" in trace and "started=True" in trace:
                    output = Path(player._rvc_preview_path)
                    audio, rate = sf.read(output)
                    assert audio.size and np.isfinite(audio).all() and rate == 48000
                    state["output"] = output
                    ids = re.findall(r"RVC preview B button: id=([0-9a-f]+)", trace)
                    assert len(ids) == 1, ids
                    state["success_id"] = ids[0]
                    for stage in (
                        "RVC preview B button",
                        "RVC preview cache",
                        "RVC preview preflight",
                        "RVC assets operation complete",
                        "RVC worker started",
                        "RVC asset verification",
                        "RVC preview output metadata",
                        "RVC preview UI completion",
                        "RVC preview playback state",
                    ):
                        assert any(
                            stage in line and f"id={ids[0]}" in line for line in trace.splitlines()
                        ), f"missing correlated trace stage: {stage}"
                    player.stop_rvc_preview()
                    state["phase"] = "cache"
                    window.after(300, check)
                    return
            elif state["phase"] == "cache":
                button.invoke()
                state["phase"] = "cache_wait"
            elif state["phase"] == "cache_wait":
                if "hit=True" in trace:
                    ids = re.findall(r"RVC preview B button: id=([0-9a-f]+)", trace)
                    assert len(ids) == 2 and ids[0] != ids[1], ids
                    assert any(
                        "RVC preview cache:" in line
                        and "hit=True" in line
                        and f"id={ids[1]}" in line
                        for line in trace.splitlines()
                    )
                    assert any(
                        "RVC preview playback dispatched:" in line and f"id={ids[1]}" in line
                        for line in trace.splitlines()
                    )
                    assert sum("RVC worker started:" in line for line in trace.splitlines()) == 1
                    player.stop_rvc_preview()
                    params["rvc_model"].set("broken")
                    state["phase"] = "failure_start"
                    window.after(300, check)
                    return
            elif state["phase"] == "failure_start":
                button.invoke()
                state["phase"] = "failure"
            elif state["phase"] == "failure":
                if "RVC preview UI completion" in trace and "ok=False" in trace:
                    ids = re.findall(r"RVC preview B button: id=([0-9a-f]+)", trace)
                    assert len(ids) == 3 and len(set(ids)) == 3, ids
                    for stage in (
                        "RVC preview cache:",
                        "RVC worker started:",
                        "RVC worker exit:",
                        "RVC preview worker failed:",
                        "RVC preview UI completion:",
                    ):
                        assert any(
                            stage in line and f"id={ids[2]}" in line for line in trace.splitlines()
                        ), stage
                    assert "Traceback" in trace
                    assert state["output"].is_file()
                    redirect._drain_queue()
                    displayed = text.get("1.0", "end-1c")
                    assert (
                        "RVC preview worker failed" in displayed
                    ), "trace did not reach GUI console"
                    assert not any(".part" in p.name for p in state["output"].parent.iterdir())
                    print("GUI_REAL_RVC_SUCCESS_CACHE_FAILURE_TRACE_OK", flush=True)
                    window.quit()
                    return
            window.after(150, check)
        except Exception as exc:
            state["error"] = exc
            window.quit()

    window.after(100, check)
    try:
        window.mainloop()
    finally:
        sys.stdout = original_stdout
        trace_path.write_text(tee.getvalue(), encoding="utf-8")
        pygame.mixer.quit()
        window.destroy()
    if state["error"]:
        raise state["error"]
    assert state["phase"] == "failure"
    print(f"GUI_REAL_RVC_TRACE_SAVED={trace_path}", flush=True)
