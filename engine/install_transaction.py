"""Staged replacement and crash recovery for a portable site-packages directory.

Callers must hold the shared environment install lock. The directory exchange
uses two renames, not an atomic exchange; the durable journal permits recovery
before the next application start. External non-cooperating readers/writers
are not protected.
"""

import json
import os
import re
import shutil
import stat
import uuid
from pathlib import Path

from engine.atomic_write import atomic_write_json


def _is_link_or_reparse(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


class EnvironmentTransaction:
    def __init__(self, site_packages):
        self.site = Path(os.path.abspath(site_packages))
        self.parent = self.site.parent
        self.journal = self.parent / ".xtts-torch-transaction.json"
        self.data = None

    def _sync_dir(self):
        # Windows does not support opening directories this way.
        try:
            fd = os.open(self.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass

    def _write(self):
        atomic_write_json(self.journal, self.data)
        self._sync_dir()

    def _load(self):
        try:
            with self.journal.open(encoding="utf-8") as f:
                data = json.load(f)
            valid_names = all(
                isinstance(data.get(key), str) and re.fullmatch(prefix + r"[0-9a-f]{32}", data[key])
                for key, prefix in (
                    ("stage", r"\.xtts-torch-stage-"),
                    ("backup", r"\.xtts-torch-backup-"),
                )
            )
            if (
                not valid_names
                or data.get("site") != self.site.name
                or type(data.get("had_site")) is not bool
                or data.get("phase") not in ("prepared", "committed")
                or data["stage"].rsplit("-", 1)[-1] != data["backup"].rsplit("-", 1)[-1]
            ):
                raise ValueError("invalid transaction journal")
            self.data = data
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise RuntimeError(
                f"Повреждён журнал установки {self.journal}; требуется ручная проверка"
            ) from exc

    @staticmethod
    def _remove(path):
        if _is_link_or_reparse(path):
            raise RuntimeError(f"Неожиданная ссылка в транзакции: {path}")
        if path.exists():
            shutil.rmtree(path)

    def recover(self):
        """Rollback uncommitted promotion, or finish cleanup of committed one."""
        if not self.journal.exists():
            return False
        self._load()
        stage = self.parent / self.data["stage"]
        backup = self.parent / self.data["backup"]
        if any(_is_link_or_reparse(path) for path in (self.site, stage, backup)):
            raise RuntimeError("Обнаружена ссылка в путях транзакции; восстановление остановлено")
        if self.data["phase"] == "committed":
            if not self.site.is_dir():
                raise RuntimeError(
                    f"Подтверждённое окружение отсутствует; резервная копия: {backup}"
                )
            self._remove(backup)
            self._remove(stage)
        elif self.data["had_site"]:
            if backup.exists():
                if self.site.exists():
                    if stage.exists():
                        raise RuntimeError(
                            "Неоднозначное состояние транзакции; сохранены все копии"
                        )
                    os.replace(self.site, stage)
                    self._sync_dir()
                os.replace(backup, self.site)
                self._sync_dir()
            elif not self.site.is_dir():
                raise RuntimeError(f"Исходное окружение и резервная копия отсутствуют: {backup}")
            self._remove(stage)
        else:
            if backup.exists():
                raise RuntimeError("Неожиданная резервная копия; восстановление остановлено")
            if self.site.exists():
                if stage.exists():
                    raise RuntimeError("Неоднозначное состояние транзакции; сохранены все копии")
                os.replace(self.site, stage)
                self._sync_dir()
            self._remove(stage)
        self.journal.unlink()
        self._sync_dir()
        self.data = None
        return True

    def prepare(self, cancel_cb=None, *, copy_existing=True):
        def check_cancel():
            if cancel_cb and cancel_cb():
                raise RuntimeError("Установка отменена при копировании окружения")

        check_cancel()
        self.parent.mkdir(parents=True, exist_ok=True)
        if self.journal.exists():
            raise RuntimeError("Сначала восстановите незавершённую установку")
        if _is_link_or_reparse(self.site) or (self.site.exists() and not self.site.is_dir()):
            raise RuntimeError("site-packages должен быть обычным каталогом, не ссылкой")
        # Never let pip follow a symlink/junction in the staged copy into the
        # original or an external directory.
        if self.site.exists() and copy_existing:
            for root, dirs, files in os.walk(self.site, followlinks=False):
                check_cancel()
                for name in dirs + files:
                    check_cancel()
                    path = Path(root) / name
                    if _is_link_or_reparse(path):
                        raise RuntimeError(f"Ссылки/junction в окружении не поддерживаются: {path}")
        token = uuid.uuid4().hex
        self.data = {
            "site": self.site.name,
            "stage": ".xtts-torch-stage-" + token,
            "backup": ".xtts-torch-backup-" + token,
            "had_site": self.site.exists(),
            "phase": "prepared",
        }
        self._write()
        stage = self.parent / self.data["stage"]
        if self.data["had_site"] and copy_existing:
            if cancel_cb is None:
                shutil.copytree(self.site, stage, symlinks=False)
            else:

                def copy_checked(src, dst):
                    check_cancel()
                    with open(src, "rb") as source, open(dst, "wb") as target:
                        while True:
                            check_cancel()
                            block = source.read(1024 * 1024)
                            if not block:
                                break
                            target.write(block)
                    shutil.copystat(src, dst)
                    return dst

                shutil.copytree(self.site, stage, symlinks=False, copy_function=copy_checked)
        else:
            stage.mkdir()
        return str(stage)

    def promote(self):
        if not self.data or self.data["phase"] != "prepared":
            raise RuntimeError("Transaction is not prepared")
        stage = self.parent / self.data["stage"]
        backup = self.parent / self.data["backup"]
        if not stage.is_dir() or backup.exists():
            raise RuntimeError("Неверное состояние каталогов транзакции")
        if self.data["had_site"]:
            os.replace(self.site, backup)
            self._sync_dir()
        elif self.site.exists():
            raise RuntimeError("site-packages неожиданно появился во время установки")
        os.replace(stage, self.site)
        self._sync_dir()

    def commit(self):
        if not self.data or not self.site.is_dir():
            raise RuntimeError("Cannot commit without a promoted environment")
        self.data["phase"] = "committed"
        self._write()
        self.recover()
