import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from engine.cancellable_process import run_cancellable
from engine.env_core import rvc_setup
from engine.install_lock import InstallLock
from engine.staged_install import staged_install


def test_cancel_stops_process_and_descendants_even_without_output(tmp_path):
    marker = tmp_path / "child-was-running"
    command = [
        sys.executable,
        "-u",
        "-c",
        "import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2]]); print('started',flush=True); time.sleep(30)",
        "import time,sys,pathlib; time.sleep(1.5); pathlib.Path(sys.argv[1]).write_text('not cancelled')",
        str(marker),
    ]
    cancel = threading.Event()
    lines = []

    def progress(line):
        lines.append(line)
        if line == "started":
            cancel.set()

    start = time.monotonic()
    with pytest.raises(InterruptedError):
        run_cancellable(
            command,
            cwd=str(tmp_path),
            env=dict(os.environ),
            cancel_event=cancel,
            progress_cb=progress,
        )
    assert time.monotonic() - start < 10
    time.sleep(2)
    assert not marker.exists()
    assert "started" in lines


def test_cancel_during_stage_copy_rolls_back_and_keeps_original(tmp_path):
    site = tmp_path / "site-packages"
    site.mkdir()
    (site / "file").write_bytes(b"original" * 100000)
    checks = []

    def cancel():
        checks.append(1)
        return len(checks) > 7

    with pytest.raises(RuntimeError, match="отменена"):
        staged_install(
            str(site),
            lambda stage: pytest.fail("build must not run"),
            lambda *args: None,
            cancel_cb=cancel,
        )
    assert (site / "file").read_bytes() == b"original" * 100000
    assert not (tmp_path / ".xtts-torch-transaction.json").exists()
    assert not list(tmp_path.glob(".xtts-torch-stage-*"))


def test_already_working_rvc_does_not_copy_or_reinstall(tmp_path, monkeypatch):
    site = tmp_path / "site"
    (site / "rvc_python").mkdir(parents=True)
    monkeypatch.setattr(rvc_setup, "SITE_PACKAGES", str(site))
    monkeypatch.setattr("engine.install_lock.INSTALL_LOCK", InstallLock(tmp_path / "lock"))
    monkeypatch.setattr(rvc_setup, "rvc_status", lambda target: {"installed": True})
    monkeypatch.setattr(
        "engine.staged_install.staged_install",
        lambda *args, **kwargs: pytest.fail("copy unnecessary"),
    )
    events = []
    assert rvc_setup.install_rvc(progress_cb=events.append)["installed"]
    assert any("копирование окружения не требуется" in event for event in events)


def test_cancel_before_work_starts_does_not_copy(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    monkeypatch.setattr(rvc_setup, "SITE_PACKAGES", str(site))
    monkeypatch.setattr("engine.install_lock.INSTALL_LOCK", InstallLock(tmp_path / "lock"))
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        rvc_setup.install_rvc(cancel_event=cancel)
    assert list(site.iterdir()) == []


def test_failed_process_termination_preserves_stage_and_journal(tmp_path):
    from engine.cancellable_process import ProcessTreeStopError

    site = tmp_path / "site-packages"
    site.mkdir()
    (site / "original").write_text("safe")

    def build(stage):
        (Path(stage) / "partial").write_text("possibly still open")
        raise ProcessTreeStopError("process may still be writing")

    with pytest.raises(ProcessTreeStopError):
        staged_install(str(site), build, lambda *args: None)
    assert (site / "original").read_text() == "safe"
    assert (tmp_path / ".xtts-torch-transaction.json").exists()
    assert len(list(tmp_path.glob(".xtts-torch-stage-*"))) == 1


def test_explicit_repair_does_not_silently_skip_work(tmp_path, monkeypatch):
    site = tmp_path / "site"
    (site / "rvc_python").mkdir(parents=True)
    monkeypatch.setattr(rvc_setup, "SITE_PACKAGES", str(site))
    monkeypatch.setattr("engine.install_lock.INSTALL_LOCK", InstallLock(tmp_path / "lock"))
    monkeypatch.setattr(
        "engine.env_core.torch_setup.torch_status", lambda *args: {"installed": False}
    )
    marker = []

    def fake_staged(*args, **kwargs):
        marker.append(True)
        return {"installed": True}

    monkeypatch.setattr("engine.staged_install.staged_install", fake_staged)
    assert rvc_setup.install_rvc(force_repair=True)["installed"]
    assert marker == [True]
