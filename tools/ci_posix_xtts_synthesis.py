"""POSIX CPU end-to-end XTTS smoke: pinned download, reference and real audio.

Uses a synthetic espeak reference, never a person's voice. CI bypasses the
interactive consent gate only for this isolated test; it does not persist a
user's consent or change the production gate.
"""

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch

from engine import xtts_engine
import engine.tts as tts

with tempfile.TemporaryDirectory(prefix="xtts-real-synthesis-") as folder:
    root = Path(folder)
    model = root / "model"
    xtts_engine.ENGINE_DIR = str(model)
    last = [0.0]

    def progress(event):
        if time.monotonic() - last[0] >= 10 or event.get("stage") == "verify":
            print(event, flush=True)
            last[0] = time.monotonic()

    result = xtts_engine.download_engine(progress_cb=progress)
    assert result.get("ok"), result
    assert xtts_engine.engine_status(deep=True)["state"] == "ok"
    reference = root / "reference.wav"
    subprocess.run(
        [
            shutil.which("espeak-ng") or shutil.which("espeak") or "espeak",
            "-s",
            "135",
            "-w",
            str(reference),
            "This is a synthetic reference voice for testing speech generation on a computer. "
            "The quick brown fox jumps over the lazy dog. It is a lovely day for a short test.",
        ],
        check=True,
    )
    # Keep all generated assets in CI's temporary directory.
    tts.BASE_DIR = str(root)
    tts.ref_processor.backup_dir = root / "library"
    tts.ref_processor.backup_dir.mkdir()
    tts.MODEL_DIR = str(model)
    tts.ensure_coqui_tos_agreed = lambda: None
    device = os.environ.get("XTTS_CI_DEVICE", "cpu")
    if device not in ("cpu", "mps", "cuda"):
        raise ValueError(f"Unsupported test device: {device}")
    if device in ("cuda", "mps"):
        if device == "cuda":
            assert torch.cuda.is_available(), "CUDA unavailable: refusing CPU fallback"
            assert torch.version.cuda == "12.1", torch.version.cuda
            torch.cuda.reset_peak_memory_stats()
        else:
            assert torch.backends.mps.is_available(), "MPS unavailable: refusing CPU fallback"
        import engine.settings_store

        engine.settings_store.load_settings = lambda: {
            "torch_device_preference": "mps" if device == "mps" else "gpu"
        }
        assert tts.detect_device() == device, f"Application did not select {device}"
    else:
        tts.detect_device = lambda: "cpu"
    torch.set_num_threads(2)
    output = root / "speech.wav"
    path = tts.run_tts(
        "This is a short test of speech generation.",
        str(reference),
        language="en",
        quality_params={"output_path_override": str(output), "word_replacer_enabled": False},
    )
    assert path and Path(path).is_file(), path
    audio, rate = sf.read(path)
    assert rate > 0 and len(audio) > rate // 10 and np.isfinite(audio).all()
    assert np.max(np.abs(audio)) > 1e-5
    if device in ("cuda", "mps"):
        model_device = next(tts.get_tts().synthesizer.tts_model.parameters()).device.type
        assert model_device == device, (model_device, device)
        if device == "cuda":
            torch.cuda.synchronize()
            peak = torch.cuda.max_memory_allocated()
            assert peak > 0, peak
            print("XTTS_CUDA_DEVICE_VERIFIED", model_device, "peak_bytes", peak, flush=True)
        else:
            encoder = tts.get_tts().synthesizer.tts_model.hifigan_decoder.speaker_encoder
            assert getattr(encoder.torch_spec, "_xtts_cpu_spectrogram", False)
            print("XTTS_MPS_DEVICE_AND_CPU_SPECTROGRAM_OK", flush=True)
    print("POSIX_REAL_XTTS_SYNTHESIS_OK", device, len(audio), rate, flush=True)
