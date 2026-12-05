"""Small opt-in helpers for the experimental Apple MPS XTTS backend."""

import os
import sys


def configure_mps_fallback(*, platform=None):
    """Configure PyTorch fallback before importing torch, without overriding the user."""
    if (sys.platform if platform is None else platform) == "darwin":
        os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")


def configure_xtts_mps(instance):
    """Compute the speaker encoder's complex spectrogram on CPU.

    PyTorch 2.2 MPS cannot represent the complex STFT output. Keep the
    remainder of the model on MPS and copy only the spectrogram across.
    Call after moving the model to MPS and before computing embeddings.
    """
    import torch

    encoder = instance.synthesizer.tts_model.hifigan_decoder.speaker_encoder
    transform = encoder.torch_spec
    if getattr(transform, "_xtts_cpu_spectrogram", False):
        return
    if not callable(transform) or not callable(getattr(transform, "cpu", None)):
        raise RuntimeError("Несовместимый XTTS speaker encoder для Apple MPS")

    class CpuSpectrogram(torch.nn.Module):
        _xtts_cpu_spectrogram = True

        def __init__(self, inner):
            super().__init__()
            self.transform = inner.cpu()

        def forward(self, audio):
            return self.transform(audio.cpu()).to(audio.device)

    encoder.torch_spec = CpuSpectrogram(transform)
