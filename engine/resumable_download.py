"""Pinned download with validated HTTP Range, safe pause and persistent partial data."""

import hashlib
import re
import threading
import urllib.request
from pathlib import Path


class DownloadControl:
    def __init__(self):
        self._condition = threading.Condition()
        self._paused = False
        self._cancelled = False

    def pause(self):
        with self._condition:
            self._paused = True

    def resume(self):
        with self._condition:
            self._paused = False
            self._condition.notify_all()

    def cancel(self):
        with self._condition:
            self._cancelled = True
            self._condition.notify_all()

    def checkpoint(self):
        with self._condition:
            while self._paused and not self._cancelled:
                self._condition.wait()
            if self._cancelled:
                raise InterruptedError("Загрузка отменена; частичный файл сохранён.")


class InvalidPartial(RuntimeError):
    """A saved partial cannot match the pinned artifact and must be preserved."""


class RangeNotSupported(RuntimeError):
    """A resumable download received a full response where restarting was disallowed."""


def download_verified(
    url,
    part,
    size,
    sha256,
    progress_cb=None,
    control=None,
    *,
    restart_if_range_ignored=True,
    replay_if_range_ignored=False,
    replay_cb=None,
    preserve_invalid=False,
):
    """Keep incomplete data on interruption; never trust it until SHA-256 matches.

    The caller must serialize writers to part. An ignored Range restarts at zero.
    Pausing waits at chunk boundaries; a blocked network read may take until timeout.
    """
    part = Path(part)
    part.parent.mkdir(parents=True, exist_ok=True)
    control = control or DownloadControl()
    control.checkpoint()
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        if preserve_invalid:
            raise InvalidPartial("Частичный файл больше ожидаемого; файл сохранён для проверки")
        part.unlink()
        offset = 0
    if offset < size:
        headers = {"User-Agent": "XTTS-Studio", "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            status = getattr(response, "status", None) or 200
            if status == 206:
                value = response.headers.get("Content-Range", "")
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", value)
                if not match or tuple(map(int, match.groups())) != (offset, size - 1, size):
                    raise RuntimeError("Сервер вернул неверный Content-Range")
            elif status == 200:
                if offset and replay_if_range_ignored:
                    remaining = offset
                    with part.open("rb") as existing:
                        while remaining:
                            control.checkpoint()
                            block = response.read(min(256 * 1024, remaining))
                            if not block:
                                raise EOFError("Сервер прервал сравнение сохранённой части")
                            if existing.read(len(block)) != block:
                                raise InvalidPartial(
                                    "Сохранённая часть отличается от источника; файл сохранён"
                                )
                            remaining -= len(block)
                            if replay_cb:
                                replay_cb(offset - remaining, offset)
                elif offset and not restart_if_range_ignored:
                    raise RangeNotSupported("Сервер не поддерживает докачку")
                else:
                    offset = 0  # ignored Range: overwrite rather than append
            else:
                raise RuntimeError(f"Неожиданный HTTP-ответ: {status}")
            with part.open("ab" if offset else "wb") as out:
                while True:
                    control.checkpoint()
                    data = response.read(256 * 1024)
                    if not data:
                        break
                    if offset + len(data) > size:
                        raise RuntimeError("Получено больше данных, чем ожидалось")
                    out.write(data)
                    offset += len(data)
                    if progress_cb:
                        progress_cb(offset, size)
    control.checkpoint()
    if offset != size:
        raise EOFError("Загрузка прервалась; частичный файл сохранён для продолжения")
    digest = hashlib.sha256()
    with part.open("rb") as source:
        while True:
            control.checkpoint()
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    if digest.hexdigest().lower() != sha256.lower():
        if preserve_invalid:
            raise InvalidPartial("SHA-256 файла не совпал; частичный файл сохранён для проверки")
        part.unlink()
        raise RuntimeError("SHA-256 архива не совпал; повреждённый файл удалён")
    return part
