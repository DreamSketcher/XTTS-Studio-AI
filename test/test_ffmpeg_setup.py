import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from engine import ffmpeg_setup
from engine.install_lock import InstallLock


@pytest.fixture
def fake_install(tmp_path, monkeypatch):
    target = tmp_path / "ffmpeg" / "bin"
    monkeypatch.setattr(ffmpeg_setup, "BIN", target)
    monkeypatch.setattr(ffmpeg_setup, "DOWNLOADS", tmp_path / "downloads")
    monkeypatch.setattr("engine.install_lock.INSTALL_LOCK", InstallLock(str(tmp_path / "lock")))
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as z:
        z.writestr("release/bin/ffmpeg.exe", b"ffmpeg-test")
        z.writestr("release/bin/ffprobe.exe", b"ffprobe-test")
        z.writestr("../../escape.txt", b"not extracted")
    data = body.getvalue()
    monkeypatch.setattr(ffmpeg_setup, "SHA256", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(ffmpeg_setup, "ARCHIVE_SIZE", len(data))
    monkeypatch.setattr(
        "engine.resumable_download.urllib.request.urlopen", lambda *args, **kwargs: io.BytesIO(data)
    )
    return target


def test_ffmpeg_download_checks_and_promotes_both_files(fake_install, monkeypatch, tmp_path):
    checked = []

    def verify(target):
        target = Path(target)
        checked.append(target)
        assert (target / "ffmpeg.exe").read_bytes() == b"ffmpeg-test"
        assert (target / "ffprobe.exe").read_bytes() == b"ffprobe-test"

    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", verify)
    assert ffmpeg_setup.install_ffmpeg()
    assert checked[0] != fake_install and checked[1] == fake_install
    assert not (tmp_path / "escape.txt").exists()


def test_ffmpeg_rejects_wrong_hash_and_preserves_old_files(fake_install, monkeypatch):
    fake_install.mkdir(parents=True)
    (fake_install / "ffmpeg.exe").write_bytes(b"previous")
    monkeypatch.setattr(ffmpeg_setup, "SHA256", "0" * 64)
    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", lambda *args: pytest.fail("must not verify"))
    with pytest.raises(RuntimeError, match="SHA-256"):
        ffmpeg_setup.install_ffmpeg()
    assert (fake_install / "ffmpeg.exe").read_bytes() == b"previous"
    assert not (fake_install / "ffprobe.exe").exists()


def test_ffmpeg_failure_after_promotion_rolls_back(fake_install, monkeypatch):
    fake_install.mkdir(parents=True)
    (fake_install / "ffmpeg.exe").write_bytes(b"previous")
    checks = []

    def verify(path):
        checks.append(path)
        if len(checks) == 2:
            raise RuntimeError("cannot run")

    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", verify)
    with pytest.raises(RuntimeError, match="cannot run"):
        ffmpeg_setup.install_ffmpeg()
    assert (fake_install / "ffmpeg.exe").read_bytes() == b"previous"
    assert not (fake_install / "ffprobe.exe").exists()


def _ffmpeg_guard(monkeypatch, accepted, statuses):
    import ast
    import sys
    import types
    from unittest.mock import MagicMock

    source = Path("gui.py").read_text(encoding="utf-8")
    function = next(
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == "_ensure_ffmpeg_before_startup"
    )
    tk = types.ModuleType("tkinter")
    tk.Tk = MagicMock()
    tk.messagebox = types.SimpleNamespace(askyesno=lambda *args, **kwargs: accepted)
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setattr(ffmpeg_setup, "ffmpeg_status", lambda: next(statuses))
    installs = []
    ns = {
        "sys": types.SimpleNamespace(platform="win32"),
        "OPEN_UPDATES_ON_STARTUP": False,
        "_show_startup_recovery_window": lambda *args, **kwargs: installs.append((args, kwargs)),
        "_startup_dependency_failure": lambda message: (_ for _ in ()).throw(RuntimeError(message)),
    }
    exec(
        compile(
            ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])),
            "gui.py",
            "exec",
        ),
        ns,
    )
    return ns[function.name], installs


def test_ffmpeg_refusal_continues_without_install(monkeypatch):
    guard, calls = _ffmpeg_guard(monkeypatch, False, iter([False]))
    guard()
    assert not calls


def test_ffmpeg_consent_verifies_after_install(monkeypatch):
    guard, calls = _ffmpeg_guard(monkeypatch, True, iter([False, True]))
    guard()
    assert calls[0][1]["ffmpeg_install"] is True


def test_ffmpeg_failed_install_stops_startup(monkeypatch):
    guard, calls = _ffmpeg_guard(monkeypatch, True, iter([False, False]))
    with pytest.raises(RuntimeError, match="FFmpeg"):
        guard()
    assert len(calls) == 1
