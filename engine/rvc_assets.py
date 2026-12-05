"""Explicit, pinned auxiliary weights for rvc-python 0.1.5.

The library normally downloads unverified pickle files itself. Never let it do
that: callers prepare these files with user consent and check them before use.
"""

import hashlib
import importlib.util
import os
import uuid
from pathlib import Path

from engine.install_lock import installation
from engine.resumable_download import DownloadControl, InvalidPartial, download_verified

REVISION = "bbb6736b97a98df0a87fe3592c0a061c53f0a75f"
BASE_URL = f"https://huggingface.co/daswer123/rvc_base/resolve/{REVISION}/"
FILES = (
    (
        "hubert_base.pt",
        189507909,
        "f54b40fd2802423a5643779c4861af1e9ee9c1564dc9d32f54f20b5ffba7db96",
    ),
    ("rmvpe.pt", 181184272, "6d62215f4306e3ca278246188607209f09af3dc77ed4232efdd069798c4ec193"),
    ("rmvpe.onnx", 361688443, "5370e71ac80af8b4b7c793d27efd51fd8bf962de3a7ede0766dac0befa3660fd"),
)
TOTAL = sum(size for _, size, _ in FILES)


def shared_package_dir():
    """Locate the currently importable shared package without importing it."""
    spec = importlib.util.find_spec("rvc_python")
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("Библиотека rvc-python не установлена")
    locations = list(spec.submodule_search_locations)
    if len(locations) != 1:
        raise RuntimeError("Не удалось определить единственный каталог rvc-python")
    return Path(locations[0])


def package_dir():
    from engine import rvc_environment

    if rvc_environment.is_worker() or rvc_environment.mode() == "isolated":
        return rvc_environment.RVC_ASSETS
    return shared_package_dir()


def _valid(path, size, expected, control=None):
    try:
        if not path.is_file() or path.stat().st_size != size:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as source:
            while True:
                if control:
                    control.checkpoint()
                block = source.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
        return digest.hexdigest() == expected
    except OSError:
        return False


def reuse_shared_assets(directory, control=None, progress_cb=None):
    """Reuse verified weights from the other selected stack via hardlinks only.

    Existing files, symlinks and unverified data are never replaced. When the
    filesystems don't support hardlinks the consented download remains available.
    """
    from engine import rvc_environment

    if rvc_environment.is_worker():
        return
    try:
        if rvc_environment.mode() == "isolated":
            source_dir = shared_package_dir() / "base_model"
        else:
            source_dir = rvc_environment.RVC_ASSETS / "base_model"
    except (ImportError, RuntimeError, ValueError):
        return
    target_dir = Path(directory) / "base_model"
    if os.path.normcase(os.path.realpath(source_dir)) == os.path.normcase(
        os.path.realpath(target_dir)
    ):
        return
    with installation("reuse RVC auxiliary weights"):
        for name, size, digest in FILES:
            if control:
                control.checkpoint()
            src, dest = source_dir / name, target_dir / name
            if progress_cb:
                progress_cb(
                    {"stage": "reuse_check", "file": name, "source": str(src), "target": str(dest)}
                )
            if dest.exists() or src.is_symlink():
                continue
            if not _valid(src, size, digest, control):
                continue
            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                os.link(src, dest)
                if progress_cb:
                    progress_cb(
                        {"stage": "reused", "file": name, "source": str(src), "target": str(dest)}
                    )
            except OSError as error:
                if progress_cb:
                    progress_cb(
                        {
                            "stage": "reuse_failed",
                            "file": name,
                            "source": str(src),
                            "target": str(dest),
                            "error": str(error),
                        }
                    )
                # Never fall back to an implicit copy; keep the original intact.
                continue


def missing_files(directory, control=None, progress_cb=None):
    directory = Path(directory) / "base_model"
    missing = []
    for name, size, digest in FILES:
        if control:
            control.checkpoint()
        path = directory / name
        if progress_cb:
            try:
                actual_size, stat_error = path.stat().st_size, None
            except OSError as error:
                actual_size, stat_error = None, f"{type(error).__name__}: {error}"
            progress_cb(
                {
                    "stage": "verify",
                    "file": name,
                    "path": str(path),
                    "size": actual_size,
                    "expected_size": size,
                    "stat_error": stat_error,
                }
            )
        valid = _valid(path, size, digest, control)
        if progress_cb:
            progress_cb({"stage": "verified", "file": name, "path": str(path), "valid": valid})
        if not valid:
            missing.append(name)
    return missing


def require_assets(directory, progress_cb=None):
    if progress_cb is None:
        missing = missing_files(directory)
    else:
        import time

        root = Path(directory) / "base_model"
        missing = []
        for name, size, digest in FILES:
            path = root / name
            start = time.monotonic()
            try:
                actual_size = path.stat().st_size
            except OSError as error:
                actual_size = None
                stat_error = f"{type(error).__name__}: {error}"
            else:
                stat_error = None
            progress_cb(
                {
                    "stage": "verify",
                    "file": name,
                    "path": str(path),
                    "size": actual_size,
                    "expected_size": size,
                    "stat_error": stat_error,
                }
            )
            valid = _valid(path, size, digest)
            progress_cb(
                {
                    "stage": "verified",
                    "file": name,
                    "valid": valid,
                    "elapsed": time.monotonic() - start,
                }
            )
            if not valid:
                missing.append(name)
    if missing:
        raise RuntimeError(
            "Вспомогательные файлы RVC отсутствуют или повреждены: "
            + ", ".join(missing)
            + ". Запустите загрузку из приложения."
        )


def prepare_assets(directory, control=None, progress_cb=None):
    """Install verified files atomically; incomplete data survives interruptions."""
    control = control or DownloadControl()
    directory = Path(directory) / "base_model"
    directory.mkdir(parents=True, exist_ok=True)
    with installation("RVC auxiliary weights"):
        done = 0
        for index, (name, size, digest) in enumerate(FILES, 1):
            control.checkpoint()
            dest = directory / name

            def event(stage, offset=0, **extra):
                if progress_cb:
                    progress_cb(
                        dict(
                            stage=stage,
                            file=name,
                            file_index=index,
                            file_count=len(FILES),
                            file_done=offset,
                            overall_done=done + offset,
                            overall_total=TOTAL,
                            **extra,
                        )
                    )

            event("verify", path=str(dest))
            valid = _valid(dest, size, digest, control)
            event("verified", path=str(dest), valid=valid)
            if not valid:
                part = directory / (name + ".part")
                offset = part.stat().st_size if part.exists() else 0
                event("resume" if offset else "start", offset)
                try:
                    download_verified(
                        BASE_URL + name,
                        part,
                        size,
                        digest,
                        progress_cb=lambda offset, total: event("download", offset),
                        control=control,
                        replay_if_range_ignored=True,
                        preserve_invalid=True,
                        replay_cb=lambda replayed, total: event(
                            "replay", offset, replay_done=replayed, replay_total=total
                        ),
                    )
                except InvalidPartial as exc:
                    saved = part.with_name(part.name + ".invalid-" + uuid.uuid4().hex)
                    os.replace(part, saved)
                    raise RuntimeError(f"{exc}; сохранён как {saved}. Повторите загрузку.") from exc
                control.checkpoint()
                os.replace(part, dest)
            done += size
            if progress_cb:
                progress_cb(
                    dict(
                        stage="saved",
                        file=name,
                        path=str(dest),
                        reused_existing=valid,
                        overall_done=done,
                        overall_total=TOTAL,
                    )
                )
