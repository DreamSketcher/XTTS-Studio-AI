"""Install the pinned Windows FFmpeg + ffprobe bundle with explicit user consent."""

import gzip
import shutil
import subprocess
import tempfile
import time
import urllib.error
import zipfile
from pathlib import Path

from engine.install_lock import installation
from engine.install_transaction import EnvironmentTransaction
from engine.resumable_download import RangeNotSupported, download_verified
from engine.staged_install import staged_install

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "ffmpeg" / "bin"
DOWNLOADS = ROOT / "python" / ".downloads"
# Gyan's GPL static 6.1.1 Windows binaries, published in a versioned release.
# Two individually pinned gzip files avoid fetching a huge full FFmpeg suite.
ASSET_BASE = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/"
ASSETS = (
    (
        "ffmpeg",
        29581307,
        "8883a3dffbd0a16cf4ef95206ea05283f78908dbfb118f73c83f4951dcc06d77",
        82797568,
    ),
    (
        "ffprobe",
        29521644,
        "f309e6223ad89d2fe54bccd420a7709b66fd27540674e92309578ed491a43c8d",
        82668032,
    ),
)
TOTAL_SIZE = sum(asset[1] for asset in ASSETS)
# Preserve users' existing nearly-finished downloads of the previous release.
LEGACY_URL = (
    "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/"
    "autobuild-2026-11-22-12-36/ffmpeg-n8.1.3-39-g660b5aa7db-win64-gpl-8.1.zip"
)
LEGACY_SHA256 = "b16431997ec2685c1baab7dc214537cdbdd48dabdd6e233d4ab0f1e316de0dc7"
LEGACY_SIZE = 197396631


def _legacy_part():
    return DOWNLOADS / f"ffmpeg-{LEGACY_SHA256}.zip.part"


def _asset_part(name, digest):
    return DOWNLOADS / f"{name}-{digest}.gz.part"


def _use_legacy_partial():
    try:
        current = _legacy_part().stat().st_size
    except OSError:
        return False
    compact_remaining = 0
    for name, size, digest, _ in ASSETS:
        try:
            downloaded = _asset_part(name, digest).stat().st_size
        except OSError:
            downloaded = 0
        if downloaded > size:
            downloaded = 0
        compact_remaining += size - downloaded
    return 0 < current <= LEGACY_SIZE and LEGACY_SIZE - current <= compact_remaining


class _Progress:
    """Throttle disk/log/UI updates; always publish the first and final value."""

    def __init__(self, callback, total, clock=time.monotonic):
        self.callback, self.total, self.clock = callback, total, clock
        self.last_time = None
        self.start_time = None
        self.start_bytes = 0

    def rebase(self, current):
        # Existing partial bytes are not network throughput.
        self.start_time, self.start_bytes = self.clock(), current
        self.last_time = None
        self.report(current)

    def report(self, current, _total=None):
        if not self.callback:
            return
        now = self.clock()
        if self.start_time is None or current < self.start_bytes:
            # If a server ignores Range, the downloader restarts at zero.
            self.start_time, self.start_bytes = now, current
            self.last_time = None
        if self.last_time is not None and now - self.last_time < 0.25 and current != self.total:
            return
        elapsed = now - self.start_time
        speed = max(0, current - self.start_bytes) / elapsed if elapsed > 0 else 0
        remaining = (self.total - current) / speed if speed > 0 else None
        label = (
            f"FFmpeg: {current} / {self.total} байт "
            f"({current / 1048576:.1f} / {self.total / 1048576:.1f} МиБ; "
            f"{speed / 1048576:.2f} МиБ/с"
        )
        if remaining is not None:
            label += f"; осталось примерно {int(remaining)} с"
        self.callback(label + ")")
        self.last_time = now


def _extract_legacy(archive, stage):
    with zipfile.ZipFile(archive) as z:
        for name in ("ffmpeg.exe", "ffprobe.exe"):
            matches = [
                item for item in z.infolist() if item.filename.lower().endswith("/bin/" + name)
            ]
            if len(matches) != 1 or matches[0].file_size > 500 * 1024 * 1024:
                raise RuntimeError(f"Неожиданное содержимое архива: {name}")
            with z.open(matches[0]) as source, (Path(stage) / name).open("wb") as dest:
                shutil.copyfileobj(source, dest, 1024 * 1024)


def _extract_gzip(archive, destination, expected_size, control):
    total = 0
    with gzip.open(archive, "rb") as source, Path(destination).open("wb") as dest:
        while True:
            if control:
                control.checkpoint()
            data = source.read(1024 * 1024)
            if not data:
                break
            total += len(data)
            if total > expected_size:
                raise RuntimeError("Распакованный файл FFmpeg больше ожидаемого")
            dest.write(data)
    if total != expected_size:
        raise RuntimeError("Неверный размер распакованного файла FFmpeg")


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
        used_parts = []

        def build(stage):
            legacy = _legacy_part()
            if _use_legacy_partial():
                if progress_cb:
                    progress_cb("Продолжаю почти завершённую загрузку прежнего архива FFmpeg.")
                reporter = _Progress(progress_cb, LEGACY_SIZE)
                reporter.rebase(legacy.stat().st_size)
                try:
                    download_verified(
                        LEGACY_URL,
                        legacy,
                        LEGACY_SIZE,
                        LEGACY_SHA256,
                        reporter.report,
                        control,
                        restart_if_range_ignored=False,
                    )
                except RangeNotSupported:
                    if progress_cb:
                        progress_cb(
                            "Сервер не поддержал докачку; использую компактные файлы. Старый архив сохранён."
                        )
                except urllib.error.HTTPError as exc:
                    if exc.code not in (404, 410):
                        raise
                    if progress_cb:
                        progress_cb(
                            "Прежний архив больше недоступен; использую компактные файлы. Старый архив сохранён."
                        )
                else:
                    if control:
                        control.checkpoint()
                    if progress_cb:
                        progress_cb("Архив проверен. Распаковываю FFmpeg и ffprobe...")
                    _extract_legacy(legacy, stage)
                    used_parts.append(legacy)
                    return True

            if progress_cb:
                progress_cb("Скачиваю компактные FFmpeg и ffprobe (около 59 МБ суммарно)...")
            reporter = _Progress(progress_cb, TOTAL_SIZE)
            completed = 0
            for name, size, digest, unpacked_size in ASSETS:
                part = _asset_part(name, digest)
                if progress_cb:
                    progress_cb(f"Загрузка {name}.exe.gz...")
                try:
                    cached = part.stat().st_size
                except OSError:
                    cached = 0
                if cached > size:
                    cached = 0
                reporter.rebase(completed + cached)

                def report(current, _size, base=completed):
                    reporter.report(base + current)

                download_verified(
                    ASSET_BASE + name + "-win32-x64.gz", part, size, digest, report, control
                )
                completed += size
                reporter.report(completed)
                used_parts.append(part)
            if control:
                control.checkpoint()
            if progress_cb:
                progress_cb("Проверено по SHA-256. Распаковываю FFmpeg и ffprobe...")
            for (name, _, _, unpacked_size), part in zip(ASSETS, used_parts):
                _extract_gzip(part, Path(stage) / (name + ".exe"), unpacked_size, control)
            return True

        def verify(target, _result):
            if control:
                control.checkpoint()
            verify_ffmpeg(target)

        result = staged_install(BIN, build, verify, progress_cb)
        for part in used_parts:
            part.unlink(missing_ok=True)
        return result
