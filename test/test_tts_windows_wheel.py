import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from engine import tts_windows_wheel as windows_wheel


def _wheel(path, extra=None):
    files = {
        "TTS/api.py": b"class TTS: pass\n",
        "TTS/__init__.py": b"",
        "TTS/.models.json": b"{}",
        "TTS/tts/utils/helpers.py": b"CYTHON = False\n",
        f"{windows_wheel.INFO}/METADATA": b"Metadata-Version: 2.1\nName: TTS\nVersion: 0.22.0\n",
        windows_wheel.WHEEL: b"Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: cp311-cp311-manylinux1_x86_64\n",
        windows_wheel.RECORD: b"",
    }
    files.update(extra or {})
    with zipfile.ZipFile(path, "w") as z:
        for name, body in files.items():
            z.writestr(name, body)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_adapt_only_changes_wheel_tag_and_record(tmp_path):
    source = tmp_path / "original.whl"
    digest = _wheel(source)
    output = tmp_path / "TTS-0.22.0-py3-none-any.whl"
    windows_wheel.adapt_wheel(source, output, digest)
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(output) as dst:
        assert set(src.namelist()) == set(dst.namelist())
        for name in src.namelist():
            if name not in (windows_wheel.WHEEL, windows_wheel.RECORD):
                assert src.read(name) == dst.read(name)
        assert b"Root-Is-Purelib: true" in dst.read(windows_wheel.WHEEL)
        assert b"Tag: py3-none-any" in dst.read(windows_wheel.WHEEL)
        assert b"TTS/api.py,sha256=" in dst.read(windows_wheel.RECORD)


@pytest.mark.parametrize("bad", ["TTS/foo.pyd", "TTS/foo.so", "TTS/../../bad", "other.py"])
def test_reject_native_or_unsafe_wheel_members(tmp_path, bad):
    source = tmp_path / "source.whl"
    digest = _wheel(source, {bad: b"bad"})
    with pytest.raises(ValueError):
        windows_wheel.adapt_wheel(source, tmp_path / "out.whl", digest)


def test_reject_unverified_wheel(tmp_path):
    source = tmp_path / "source.whl"
    _wheel(source)
    with pytest.raises(ValueError, match="SHA-256"):
        windows_wheel.adapt_wheel(source, tmp_path / "out.whl", "0" * 64)
    assert not (tmp_path / "out.whl").exists()


def test_missing_metadata_or_bad_tag_is_rejected(tmp_path):
    source = tmp_path / "source.whl"
    digest = _wheel(source, {windows_wheel.WHEEL: b"Tag: win_amd64\n"})
    with pytest.raises(ValueError, match="метаданные"):
        windows_wheel.adapt_wheel(source, tmp_path / "out.whl", digest)


def test_prepared_wheel_installs_with_real_pip(tmp_path):
    from engine.first_run import _run_pip
    import subprocess
    import sys

    source = tmp_path / "source.whl"
    digest = _wheel(source)
    wheel = windows_wheel.adapt_wheel(source, tmp_path / "TTS-0.22.0-py3-none-any.whl", digest)
    target = tmp_path / "site"
    _run_pip(["install", "--no-index", "--no-deps", "--target", str(target), str(wheel)], None)
    code = "import sys;sys.path.insert(0,sys.argv[1]);import TTS.api;import importlib.metadata;assert importlib.metadata.version('TTS')=='0.22.0'"
    subprocess.run([sys.executable, "-I", "-S", "-c", code, str(target)], check=True)


def test_repair_installs_in_staged_environment_and_verifies(tmp_path, monkeypatch):
    from engine.install_lock import InstallLock

    target = tmp_path / "site"
    target.mkdir()
    (target / "keep.txt").write_text("retained")
    source = tmp_path / "source.whl"
    digest = _wheel(source)
    wheel = windows_wheel.adapt_wheel(source, tmp_path / "TTS-0.22.0-py3-none-any.whl", digest)
    monkeypatch.setattr("engine.install_lock.INSTALL_LOCK", InstallLock(str(tmp_path / "lock")))
    monkeypatch.setattr(windows_wheel, "prepare_wheel", lambda *args: wheel)
    checks = []
    monkeypatch.setattr(
        windows_wheel, "verify_tts_target", lambda path, result: checks.append(Path(path))
    )
    assert windows_wheel.install_windows_tts(str(target))
    assert len(checks) == 2 and checks[0] != target and checks[1] == target
    assert (target / "TTS/api.py").is_file()
    assert (target / "keep.txt").read_text() == "retained"


def test_failed_tts_repair_rolls_back(tmp_path, monkeypatch):
    from engine.install_lock import InstallLock

    target = tmp_path / "site"
    target.mkdir()
    (target / "keep.txt").write_text("original")
    source = tmp_path / "source.whl"
    digest = _wheel(source)
    wheel = windows_wheel.adapt_wheel(source, tmp_path / "TTS-0.22.0-py3-none-any.whl", digest)
    monkeypatch.setattr("engine.install_lock.INSTALL_LOCK", InstallLock(str(tmp_path / "lock")))
    monkeypatch.setattr(windows_wheel, "prepare_wheel", lambda *args: wheel)
    monkeypatch.setattr(
        windows_wheel,
        "verify_tts_target",
        lambda *args: (_ for _ in ()).throw(RuntimeError("bad import")),
    )
    with pytest.raises(RuntimeError, match="bad import"):
        windows_wheel.install_windows_tts(str(target))
    assert (target / "keep.txt").read_text() == "original"
    assert not (target / "TTS").exists()
