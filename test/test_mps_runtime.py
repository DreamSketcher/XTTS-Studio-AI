"""Apple MPS stays opt-in and preserves CPU/Windows behavior."""

import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine import mps_runtime


def test_fallback_only_macos_and_never_overrides_explicit_choice(monkeypatch):
    monkeypatch.delenv("PYTORCH_ENABLE_MPS_FALLBACK", raising=False)
    mps_runtime.configure_mps_fallback(platform="linux")
    assert "PYTORCH_ENABLE_MPS_FALLBACK" not in os.environ
    mps_runtime.configure_mps_fallback(platform="darwin")
    assert os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] == "1"
    monkeypatch.setenv("PYTORCH_ENABLE_MPS_FALLBACK", "0")
    mps_runtime.configure_mps_fallback(platform="darwin")
    assert os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] == "0"


def test_mps_device_selection_is_explicit_and_macos_only(monkeypatch):
    fake = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: True),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
    )
    monkeypatch.setitem(sys.modules, "torch", fake)
    spec = importlib.util.spec_from_file_location(
        "test_mps_tts_device", Path(__file__).resolve().parents[1] / "engine/tts/device.py"
    )
    device = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(device)
    monkeypatch.setattr(device.sys, "platform", "darwin")
    monkeypatch.setattr(
        "engine.settings_store.load_settings", lambda: {"torch_device_preference": "mps"}
    )
    assert device.detect_device() == "mps"
    monkeypatch.setattr(fake.backends.mps, "is_available", lambda: False)
    with pytest.raises(RuntimeError, match="MPS"):
        device.detect_device()
    monkeypatch.setattr(device.sys, "platform", "win32")
    monkeypatch.setattr(fake.backends.mps, "is_available", lambda: True)
    with pytest.raises(RuntimeError, match="MPS"):
        device.detect_device()
    monkeypatch.setattr(
        "engine.settings_store.load_settings", lambda: {"torch_device_preference": "gpu"}
    )
    assert device.detect_device() == "cuda"


def test_spectrogram_runs_on_cpu_and_returns_to_input_device(monkeypatch):
    class Module:
        def __call__(self, *args):
            return self.forward(*args)

    class Tensor:
        def __init__(self, device):
            self.device = device

        def cpu(self):
            return Tensor("cpu")

        def to(self, device):
            return Tensor(device)

    class Transform:
        def cpu(self):
            return self

        def __call__(self, audio):
            assert audio.device == "cpu"
            return Tensor("cpu")

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(nn=SimpleNamespace(Module=Module)))
    encoder = SimpleNamespace(torch_spec=Transform())
    instance = SimpleNamespace(
        synthesizer=SimpleNamespace(
            tts_model=SimpleNamespace(hifigan_decoder=SimpleNamespace(speaker_encoder=encoder))
        )
    )
    mps_runtime.configure_xtts_mps(instance)
    wrapper = encoder.torch_spec
    assert wrapper(Tensor("mps")).device == "mps"
    mps_runtime.configure_xtts_mps(instance)
    assert encoder.torch_spec is wrapper


def test_unknown_spectrogram_fails_instead_of_silently_misconfiguring(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(nn=SimpleNamespace(Module=object)))
    encoder = SimpleNamespace(torch_spec=None)
    instance = SimpleNamespace(
        synthesizer=SimpleNamespace(
            tts_model=SimpleNamespace(hifigan_decoder=SimpleNamespace(speaker_encoder=encoder))
        )
    )
    with pytest.raises(RuntimeError, match="speaker encoder"):
        mps_runtime.configure_xtts_mps(instance)
