"""Adapt Coqui's pinned TTS 0.22.0 wheel for Windows without compiling Cython.

The official CPython 3.11 Linux wheel is Python-only despite its platform tag.
Upstream TTS includes a NumPy fallback for its optional monotonic-align module.
We verify the exact PyPI artifact and refuse to retag it if it contains any
native binaries; no unverified archive contents are executed during conversion.
"""

import base64
import csv
import hashlib
import io
import stat
import zipfile
from pathlib import Path, PurePosixPath

from engine.resumable_download import download_verified

URL = (
    "https://files.pythonhosted.org/packages/cf/0a/"
    "4226483dea1a6332f1df64090390fa53ea49d97aad83d1f14efd0cbeb04a/"
    "TTS-0.22.0-cp311-cp311-manylinux1_x86_64.whl"
)
SHA256 = "332cdf63a7d9f91dcb38c50c3e778a8080b3551cd4e1a901cfc58acb90cd3f58"
SIZE = 937997
INFO = "TTS-0.22.0.dist-info"
WHEEL = f"{INFO}/WHEEL"
RECORD = f"{INFO}/RECORD"


def adapt_wheel(source, destination, expected_sha256=SHA256):
    """Retag the verified, pure-Python artifact and regenerate its wheel RECORD."""
    source = Path(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != expected_sha256:
        raise ValueError("SHA-256 официального TTS wheel не совпал")
    destination = Path(destination)
    rows = []
    seen = set()
    with (
        zipfile.ZipFile(source) as src,
        zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as dst,
    ):
        for item in src.infolist():
            name = item.filename
            path = PurePosixPath(name)
            mode = item.external_attr >> 16
            if (
                item.is_dir()
                or path.is_absolute()
                or "\\" in name
                or any(part in ("", ".", "..") for part in path.parts)
                or not (name.startswith("TTS/") or name.startswith(INFO + "/"))
                or name in seen
                or stat.S_ISLNK(mode)
                or item.file_size > 20 * 1024 * 1024
            ):
                raise ValueError(f"Небезопасное содержимое TTS wheel: {name}")
            seen.add(name)
            if name.lower().endswith((".so", ".pyd", ".dll", ".dylib", ".exe")):
                raise ValueError(f"TTS wheel содержит нативный файл: {name}")
            if name == RECORD:
                continue
            content = src.read(item)
            if name == WHEEL:
                original = content.decode("utf-8")
                if (
                    "Root-Is-Purelib: false" not in original
                    or "Tag: cp311-cp311-manylinux1_x86_64" not in original
                ):
                    raise ValueError("Неожиданные метаданные официального TTS wheel")
                content = (
                    original.replace("Root-Is-Purelib: false", "Root-Is-Purelib: true")
                    .replace("Tag: cp311-cp311-manylinux1_x86_64", "Tag: py3-none-any")
                    .encode("utf-8")
                )
            dst.writestr(name, content)
            encoded = (
                base64.urlsafe_b64encode(hashlib.sha256(content).digest())
                .rstrip(b"=")
                .decode("ascii")
            )
            rows.append((name, "sha256=" + encoded, str(len(content))))
        required = {
            WHEEL,
            RECORD,
            f"{INFO}/METADATA",
            "TTS/api.py",
            "TTS/tts/utils/helpers.py",
            "TTS/.models.json",
        }
        if not required.issubset(seen):
            raise ValueError("В официальном TTS wheel отсутствуют обязательные файлы")
        output = io.StringIO(newline="")
        writer = csv.writer(output, lineterminator="\n")
        writer.writerows(rows + [(RECORD, "", "")])
        dst.writestr(RECORD, output.getvalue().encode("utf-8"))
    return destination


def prepare_wheel(temp_dir, cache_dir, progress_cb=None):
    """Download only after the caller has obtained installation consent."""
    archive = Path(cache_dir) / f"tts-{SHA256}.whl.part"

    def report(current, total):
        if progress_cb:
            progress_cb(f"Официальный TTS 0.22.0: {current} / {total} байт")

    download_verified(URL, archive, SIZE, SHA256, report)
    if progress_cb:
        progress_cb("Проверенный TTS: подготовка совместимого Python-wheel без компилятора C++...")
    return adapt_wheel(archive, Path(temp_dir) / "TTS-0.22.0-py3-none-any.whl")


def verify_tts_target(target, _result):
    """Check the repaired TTS imports from this target in an isolated process."""
    import subprocess
    import sys

    probe = r"""import importlib.metadata, pathlib, sys
sys.path.insert(0, sys.argv[1])
import TTS.api
from TTS.tts.models.xtts import Xtts
from TTS.tts.utils.helpers import maximum_path
assert importlib.metadata.version("TTS") == "0.22.0"
assert pathlib.Path(TTS.api.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1]).resolve())
print("TTS_REPAIR_OK")
"""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", probe, str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    if result.returncode or "TTS_REPAIR_OK" not in result.stdout.splitlines():
        detail = (result.stderr or result.stdout or f"код {result.returncode}").strip()[-2000:]
        raise RuntimeError(f"Проверка TTS после восстановления не прошла: {detail}")


def install_windows_tts(target, progress_cb=None, *, _lock_held=False):
    """Reinstall the pinned wheel in a staged copy; the caller obtains consent."""
    import tempfile

    from engine.first_run import ROOT, _run_pip
    from engine.install_lock import installation
    from engine.staged_install import staged_install

    with installation("TTS repair", already_held=_lock_held):

        def build(stage):
            with tempfile.TemporaryDirectory(prefix="xtts-tts-wheel-") as temp:
                wheel = prepare_wheel(temp, ROOT / "python" / ".downloads", progress_cb)
                _run_pip(
                    [
                        "install",
                        "--no-index",
                        "--no-deps",
                        "--upgrade",
                        "--target",
                        stage,
                        str(wheel),
                    ],
                    progress_cb,
                )
            return True

        return staged_install(target, build, verify_tts_target, progress_cb)
