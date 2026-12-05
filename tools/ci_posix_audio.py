"""Real audio export on POSIX without an XTTS model or mock FFmpeg."""

import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

import numpy as np
import soundfile as sf

# This audio-only check does not load an ML model.
sys.modules["torch"] = types.ModuleType("torch")
import engine.tts  # noqa: E402
from engine.tts import export  # noqa: E402

if sys.platform == "win32":
    raise SystemExit("This check requires Linux or macOS")
ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
assert ffmpeg and ffprobe, "install ffmpeg and ffprobe before running this check"
assert os.path.realpath(export.AudioSegment.converter) == os.path.realpath(ffmpeg)

with tempfile.TemporaryDirectory(prefix="xtts-posix-audio-") as folder:
    root = Path(folder)
    source = root / "source.wav"
    samples = np.arange(24000, dtype=np.float32) / 24000
    sf.write(source, 0.2 * np.sin(2 * np.pi * 220 * samples), 24000, subtype="PCM_16")
    items = [
        {
            "path": str(source),
            "source_text": "fixture",
            "processed_text": "fixture",
            "no_pause": False,
        }
    ]
    for fmt in ("wav", "mp3"):
        output = export.export_audio(
            items,
            {"export_format": fmt, "de_esser_intensity": 0, "trim_mode": "off"},
            str(root / "result.wav"),
            False,
            None,
            types.SimpleNamespace(get_pause_ms=lambda *_: 0),
            lambda _: None,
            lambda *_: None,
            lambda: False,
        )
        audio = export.AudioSegment.from_file(output)
        assert audio.frame_rate == 24000 and len(audio) >= 900
        assert Path(output).is_file() and Path(output).stat().st_size > 100
    assert source.exists()
print(f"POSIX_AUDIO_EXPORT_OK ffmpeg={ffmpeg} ffprobe={ffprobe}", flush=True)
