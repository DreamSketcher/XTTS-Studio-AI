"""Cooperative, process-wide and inter-process lock for environment writers.

The lock file is permanent: unlinking a locked file can create two independent
locks. OS locks are released automatically when a process exits or crashes.
"""

import os
import threading
from contextlib import contextmanager

from engine.paths import BASE_DIR


class InstallLock:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        self._thread_lock = threading.Lock()
        self._file = None
        self._kind = None

    def acquire(self, kind):
        if not self._thread_lock.acquire(blocking=False):
            return False
        file = None
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            file = open(self.path, "a+b")
            if os.name == "nt":
                import msvcrt

                # Windows locks a byte range; the file must contain that byte.
                if os.fstat(file.fileno()).st_size == 0:
                    file.write(b"0")
                    file.flush()
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._file = file
            self._kind = kind
            return True
        except (BlockingIOError, OSError):
            if file is not None:
                file.close()
            self._thread_lock.release()
            return False
        except BaseException:
            if file is not None:
                file.close()
            self._thread_lock.release()
            raise

    def release(self):
        file = self._file
        if file is None:
            raise RuntimeError("Install lock is not held")
        try:
            if os.name == "nt":
                import msvcrt

                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(file.fileno(), fcntl.LOCK_UN)
        finally:
            file.close()
            self._file = None
            self._kind = None
            self._thread_lock.release()

    @property
    def running(self):
        return self._thread_lock.locked()

    @property
    def kind(self):
        return self._kind or "в другом процессе"


INSTALL_LOCK = InstallLock(os.path.join(BASE_DIR, "python", ".environment-install.lock"))


@contextmanager
def installation(kind, *, already_held=False):
    if already_held:
        if not INSTALL_LOCK.running:
            raise RuntimeError("Install lock was not acquired by the caller")
        yield
        return
    if not INSTALL_LOCK.acquire(kind):
        raise RuntimeError("Уже выполняется другая установка окружения")
    try:
        yield
    finally:
        INSTALL_LOCK.release()
