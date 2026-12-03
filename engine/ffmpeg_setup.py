"""Install the pinned Windows FFmpeg + ffprobe bundle with explicit user consent."""

import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from engine.install_lock import installation
from engine.install_transaction import EnvironmentTransaction
from engine.resumable_download import download_verified
from engine.staged_install import staged_install

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "ffmpeg" / "bin"
DOWNLOADS = ROOT / "python" / ".downloads"
URL = (
    "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/"
    "autobuild-2026-11-22-12-36/ffmpeg-n8.1.3-39-g660b5aa7db-win64-gpl-8.1.zip"
)
SHA256 = "b16431997ec2685c1baab7dc214537cdbdd48dabdd6e233d4ab0f1e316de0dc7"
ARCHIVE_SIZE = 197396631


def verify_ffmpeg(target=BIN):
    target = Path(target)
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        path = target / name
        if not path.is_file():
            raise RuntimeError(f"Отсутствует {path}")
        result = subprocess.run([str(path), "-version"], capture_output=True, timeout=20)
        if result.returncode:
            raise RuntimeError(f"{name} не запускается (код {result.returncode})")
    with tempfile.TemporaryDirectory(prefix="xtts-ffmpeg-test-") as temp:
        output = Path(temp) / "test.mp3"
        encode = subprocess.run(
            [
                str(target / "ffmpeg.exe"),
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:cl=mono",
                "-t",
                "0.1",
                "-c:a",
                "libmp3lame",
                "-y",
                str(output),
            ],
            capture_output=True,
            timeout=30,
        )
        if encode.returncode or not output.is_file() or not output.stat().st_size:
            raise RuntimeError("FFmpeg не прошёл тест кодирования MP3")
        probe = subprocess.run(
            [
                str(target / "ffprobe.exe"),
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                str(output),
            ],
            capture_output=True,
            timeout=20,
        )
        if probe.returncode:
            raise RuntimeError("ffprobe не прошёл проверку MP3")


def ffmpeg_status():
    try:
        verify_ffmpeg(BIN)
        return True
    except (OSError, subprocess.SubprocessError, RuntimeError):
        return False


def install_ffmpeg(progress_cb=None, *, _lock_held=False, control=None):
    """The caller must obtain informed user permission before calling this."""
    with installation("ffmpeg", already_held=_lock_held):
        EnvironmentTransaction(BIN).recover()

        def build(stage):
            if progress_cb:
                progress_cb("Скачиваю закреплённый FFmpeg/ffprobe (~197 МБ)...")
            archive = DOWNLOADS / f"ffmpeg-{SHA256}.zip.part"

            def report(current, total):
                if progress_cb:
                    progress_cb(f"FFmpeg: {current} / {total} байт")

            download_verified(URL, archive, ARCHIVE_SIZE, SHA256, report, control)
            if control:
                control.checkpoint()
            if progress_cb:
                progress_cb("Архив проверен. Распаковываю FFmpeg и ffprobe...")
            with zipfile.ZipFile(archive) as z:
                for name in ("ffmpeg.exe", "ffprobe.exe"):
                    matches = [
                        item
                        for item in z.infolist()
                        if item.filename.lower().endswith("/bin/" + name)
                    ]
                    if len(matches) != 1 or matches[0].file_size > 500 * 1024 * 1024:
                        raise RuntimeError(f"Неожиданное содержимое архива: {name}")
                    with z.open(matches[0]) as source, (Path(stage) / name).open("wb") as dest:
                        shutil.copyfileobj(source, dest, 1024 * 1024)
            return True

        def verify(target, _result):
            if control:
                control.checkpoint()
            verify_ffmpeg(target)

        result = staged_install(BIN, build, verify, progress_cb)
        (DOWNLOADS / f"ffmpeg-{SHA256}.zip.part").unlink(missing_ok=True)
        return result
