"""Real offline inference after explicit pinned-asset preparation; random test model, not a voice."""

import os
from pathlib import Path
import tempfile

import numpy as np
import soundfile as sf
import torch
from rvc_python.lib.infer_pack.models import SynthesizerTrnMs768NSFsid
from engine.rvc_pipeline import RVCPostProcessor, mark_rvc_checkpoint_trusted

# Small, randomly initialized v2 generator. The output is not meaningful speech,
# but exercises real checkpoint loading, HuBERT, RMVPE, and WAV conversion.
config = [
    1025,
    36,
    32,
    32,
    64,
    2,
    2,
    3,
    0,
    "1",
    [3],
    [[1, 3, 5]],
    [12, 10, 2, 2],
    128,
    [24, 20, 4, 4],
    1,
    64,
    48000,
]
device = os.environ.get("XTTS_CI_RVC_DEVICE", "cpu:0")
if device == "cuda:0":
    assert torch.cuda.is_available() and torch.version.cuda == "12.1", "CUDA unavailable"
elif device != "cpu:0":
    raise ValueError(f"Unsupported RVC test device: {device}")
torch.manual_seed(0)
torch.set_num_threads(2)
with tempfile.TemporaryDirectory(prefix="rvc-inference-") as folder:
    root = Path(folder)
    model = SynthesizerTrnMs768NSFsid(*config, is_half=False)
    weights = model.state_dict()
    torch.save({"config": config, "weight": weights, "f0": 1, "version": "v2"}, root / "test.pth")
    del model, weights
    mark_rvc_checkpoint_trusted(str(root / "test.pth"), source="generated CI fixture")
    source = root / "input.wav"
    output = root / "output.wav"
    x = np.arange(16000, dtype=np.float32) / 16000
    sf.write(source, 0.1 * np.sin(2 * np.pi * 220 * x), 16000)
    # The processor disables the library's own unverified downloader.
    processor = RVCPostProcessor(models_dir=str(root), device=device)
    processor.run_inference_via_lib(
        str(source),
        str(output),
        "test",
        f0_method="rmvpe",
        index_rate=0,
        protect=0.12,
        rms_mix_rate=0.7,
        filter_radius=1,
    )
    data, rate = sf.read(output)
    assert len(data) > 0 and np.isfinite(data).all() and rate == 48000
    print("REAL_RVC_INFERENCE_OK", device, flush=True)
