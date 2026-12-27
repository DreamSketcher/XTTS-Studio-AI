"""Consented first installation of the frozen base environment into an empty target."""

import os
from collections import deque
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from engine.install_lock import installation
from engine.install_transaction import EnvironmentTransaction
from engine.staged_install import staged_install

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "python" / "xtts_env" / "Lib" / "site-packages"
REQUIREMENTS = ROOT / "requirements.txt"


def is_empty_target(target=TARGET):
    path = Path(target)
    if path.is_symlink():
        return False
    return not path.exists() or (path.is_dir() and not any(path.iterdir()))


def _requirements_without_torch(path, *, windows_tts=False, platform=None):
    """Reject arbitrary pip options, URLs and unpinned requirements."""
    platform = sys.platform if platform is None else platform
    lines = []
    family = {"torch", "torchaudio", "torchvision"}
    seen = set()
    pattern = re.compile(r"^([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)(?:\s*;\s*[^#]+)?$")
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = pattern.fullmatch(line)
        if not match:
            raise ValueError(f"Небезопасная или незакреплённая зависимость: {line}")
        name = re.sub(r"[-_.]+", "-", match.group(1)).lower()
        if name in seen:
            raise ValueError(f"Повтор зависимости: {name}")
        seen.add(name)
        if name in family:
            expected = {"torch": "2.2.2", "torchaudio": "2.2.2", "torchvision": "0.17.2"}
            if match.group(2) != expected[name] or ";" in line:
                raise ValueError(f"Несовместимая фиксация {name}: {line}")
        elif name == "tkinterdnd2" and platform == "darwin":
            # 0.4.4.1 bundles a Tcl 9-only arm64 dylib, incompatible with
            # Python 3.11's Tcl/Tk 8.6. Keep Windows/Linux pins unchanged.
            if match.group(2) != "0.4.4.1" or ";" in line:
                raise ValueError(f"Неожиданная версия tkinterdnd2: {line}")
            lines.append("tkinterdnd2==0.4.3")
        elif name == "tts" and windows_tts:
            if match.group(2) != "0.22.0" or ";" in line:
                raise ValueError(f"Несовместимая фиксация TTS: {line}")
        else:
            lines.append(line)
    if windows_tts and "tts" not in seen:
        raise ValueError("В requirements.txt отсутствует TTS==0.22.0")
    if not family.issubset(seen):
        raise ValueError("В requirements.txt отсутствует зафиксированное семейство PyTorch")
    return lines


def _run_pip(args, progress_cb):
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-I", "-m", "pip", *args],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    tail = deque(maxlen=8)
    try:
        for line in proc.stdout:
            tail.append(line.rstrip()[-500:])
            if progress_cb:
                try:
                    progress_cb(line.rstrip())
                except Exception:
                    pass
    finally:
        proc.wait()
    if proc.returncode:
        detail = "\n".join(tail)[-2000:]
        raise RuntimeError(
            f"Установка зависимостей pip завершилась с кодом {proc.returncode}.\n{detail}"
        )


def _verify_target(target, _result):
    # -I -S avoids importing third-party packages from the runtime or user site.
    probe = r"""import sys
sys.path.insert(0, sys.argv[1])
import numpy as np
assert np.array([1, 2, 3]).sum() == 6
import torch, torchaudio, torchvision
assert torch.__version__.split('+')[0] == '2.2.2'
assert torchaudio.__version__.split('+')[0] == '2.2.2'
assert torchvision.__version__.split('+')[0] == '0.17.2'
assert not torch.version.cuda
assert torch.tensor([1.0, 2.0]).sum().item() == 3.0
from TTS.api import TTS
from TTS.tts.models.xtts import Xtts
from TTS.tts.utils.helpers import CYTHON, maximum_path
if sys.platform == 'win32':
    assert not CYTHON, 'Windows TTS wheel unexpectedly contains a native alignment extension'
    values = torch.zeros((1, 2, 3))
    alignment = maximum_path(values, torch.ones_like(values))
    assert alignment.shape == values.shape and alignment.sum().item() == 3
import soundfile, pygame, customtkinter, pkg_resources
from num2words import num2words
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
assert num2words(123, lang='ru')
print('FIRST_RUN_OK')
"""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", probe, str(target)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    if result.returncode or "FIRST_RUN_OK" not in result.stdout.splitlines():
        detail = (result.stderr or result.stdout or f"код {result.returncode}").strip()[-2000:]
        from engine.windows_vc_runtime import torch_dll_hint

        raise RuntimeError(
            f"Проверка базовых зависимостей не прошла: {detail}{torch_dll_hint(detail)}"
        )


def _needs_windows_tts():
    return sys.platform == "win32"


def install_first_environment(progress_cb=None, *, _lock_held=False):
    """Caller must obtain explicit user permission before calling this function."""
    with installation("first installation", already_held=_lock_held):
        EnvironmentTransaction(TARGET).recover()
        if not is_empty_target(TARGET):
            raise RuntimeError("Первичная установка разрешена только в пустое окружение")
        windows_tts = _needs_windows_tts()
        if sys.platform == "win32":
            from engine.windows_vc_runtime import missing_runtime, runtime_explanation

            missing = missing_runtime(TARGET)
            if missing:
                raise RuntimeError(runtime_explanation(missing))
        lines = _requirements_without_torch(REQUIREMENTS, windows_tts=windows_tts)

        def build(stage):
            if progress_cb:
                progress_cb("Устанавливаю закреплённые пакеты в отдельную копию окружения...")
            with tempfile.TemporaryDirectory(prefix="xtts-first-") as temp:
                req = Path(temp) / "requirements.txt"
                req.write_text("\n".join(lines) + "\n", encoding="utf-8")
                _run_pip(
                    [
                        "install",
                        "--no-deps",
                        "--index-url",
                        "https://pypi.org/simple",
                        "--target",
                        stage,
                        "-r",
                        str(req),
                    ],
                    progress_cb,
                )
                if windows_tts:
                    from engine.tts_windows_wheel import prepare_wheel

                    wheel = prepare_wheel(temp, ROOT / "python" / ".downloads", progress_cb)
                    _run_pip(
                        ["install", "--no-index", "--no-deps", "--target", stage, str(wheel)],
                        progress_cb,
                    )
                _run_pip(
                    [
                        "install",
                        "--no-deps",
                        "--index-url",
                        "https://download.pytorch.org/whl/cpu",
                        "--target",
                        stage,
                        "torch==2.2.2",
                        "torchaudio==2.2.2",
                        "torchvision==0.17.2",
                    ],
                    progress_cb,
                )
            return True

        return staged_install(TARGET, build, _verify_target, progress_cb)
