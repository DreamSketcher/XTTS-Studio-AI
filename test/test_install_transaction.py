import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import zipfile

import pytest

from engine.install_lock import InstallLock
from engine.install_transaction import EnvironmentTransaction


def test_file_lock_blocks_other_process_and_recovers_after_crash(tmp_path):
    lock_path = tmp_path / "install.lock"
    script = (
        "from engine.install_lock import InstallLock\n"
        "import sys,time\n"
        "lock=InstallLock(sys.argv[1])\n"
        "print('locked' if lock.acquire('child') else 'busy', flush=True)\n"
        "time.sleep(60)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-u", "-c", script, str(lock_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout.readline().strip() == "locked"
        lock = InstallLock(lock_path)
        assert not lock.acquire("parent")
        proc.kill()
        proc.wait(timeout=10)
        assert lock.acquire("parent")
        lock.release()
        assert lock_path.exists()  # never unlink: it would allow split locks
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        proc.stdout.close()
        proc.stderr.close()


def test_lock_can_be_released_by_gui_worker(tmp_path):
    lock = InstallLock(tmp_path / "lock")
    assert lock.acquire("gui")
    thread = threading.Thread(target=lock.release)
    thread.start()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert lock.acquire("new operation")
    lock.release()


def make_site(tmp_path):
    site = tmp_path / "site-packages"
    site.mkdir()
    (site / "old.txt").write_text("original")
    return site


def test_promote_commit_preserves_other_packages(tmp_path):
    site = make_site(tmp_path)
    tx = EnvironmentTransaction(site)
    stage = Path(tx.prepare())
    (stage / "new.txt").write_text("new")
    assert not (site / "new.txt").exists()
    tx.promote()
    assert (site / "new.txt").read_text() == "new"
    tx.commit()
    assert (site / "old.txt").read_text() == "original"
    assert not tx.journal.exists()
    assert not list(tmp_path.glob(".xtts-torch-*-*"))


@pytest.mark.parametrize("point", ["copy", "old-renamed", "promoted"])
def test_crash_recovery_restores_old_environment(tmp_path, point):
    site = make_site(tmp_path)
    script = r"""
import os, sys
from pathlib import Path
from engine.install_transaction import EnvironmentTransaction
site = Path(sys.argv[1]); point = sys.argv[2]
tx = EnvironmentTransaction(site)
stage = Path(tx.prepare())
(stage / 'new.txt').write_text('new')
if point == 'old-renamed':
    os.replace(site, tx.parent / tx.data['backup'])
if point == 'promoted':
    tx.promote()
os._exit(17)
"""
    proc = subprocess.run([sys.executable, "-c", script, str(site), point], timeout=30)
    assert proc.returncode == 17
    tx = EnvironmentTransaction(site)
    assert tx.recover()
    assert (site / "old.txt").read_text() == "original"
    assert not (site / "new.txt").exists()
    assert not tx.journal.exists()


def test_fresh_install_crash_restores_absence(tmp_path):
    site = tmp_path / "site-packages"
    tx = EnvironmentTransaction(site)
    stage = Path(tx.prepare())
    (stage / "new.txt").write_text("new")
    tx.promote()
    assert site.exists()
    EnvironmentTransaction(site).recover()
    assert not site.exists()


def test_failed_second_rename_can_be_rolled_back(tmp_path, monkeypatch):
    site = make_site(tmp_path)
    tx = EnvironmentTransaction(site)
    tx.prepare()
    original_replace = os.replace

    def replace(src, dst):
        if Path(src).name.startswith(".xtts-torch-stage-") and Path(dst) == site:
            raise PermissionError("simulated Windows locked directory")
        return original_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(PermissionError):
        tx.promote()
    tx.recover()
    assert (site / "old.txt").read_text() == "original"


def test_bad_journal_does_not_delete_arbitrary_paths(tmp_path):
    site = make_site(tmp_path)
    protected = tmp_path / "protected"
    protected.mkdir()
    (protected / "important").write_text("safe")
    tx = EnvironmentTransaction(site)
    tx.journal.write_text(
        json.dumps(
            {
                "site": site.name,
                "stage": "../protected",
                "backup": "../protected",
                "had_site": True,
                "phase": "prepared",
            }
        )
    )
    with pytest.raises(RuntimeError, match="журнал"):
        tx.recover()
    assert (protected / "important").read_text() == "safe"


def test_copy_rejects_symlink_before_modifying_target(tmp_path):
    site = make_site(tmp_path)
    try:
        (site / "link").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    tx = EnvironmentTransaction(site)
    with pytest.raises(RuntimeError, match="Ссылки"):
        tx.prepare()
    assert (site / "old.txt").read_text() == "original"
    assert not tx.journal.exists()


def test_real_pip_install_is_confined_to_staging(tmp_path):
    site = make_site(tmp_path)
    wheel = tmp_path / "sample_pkg-1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("sample_pkg/__init__.py", "value = 42\n")
        z.writestr(
            "sample_pkg-1.0.dist-info/METADATA",
            "Metadata-Version: 2.1\nName: sample-pkg\nVersion: 1.0\n",
        )
        z.writestr(
            "sample_pkg-1.0.dist-info/WHEEL",
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        z.writestr("sample_pkg-1.0.dist-info/RECORD", "")
    tx = EnvironmentTransaction(site)
    stage = tx.prepare()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--target",
            stage,
            str(wheel),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    assert not (site / "sample_pkg").exists()
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0,sys.argv[1]); import sample_pkg; assert sample_pkg.value == 42",
            stage,
        ],
        check=True,
        timeout=15,
    )
    tx.promote()
    tx.commit()
    assert (site / "sample_pkg" / "__init__.py").exists()


def test_recovery_finalizes_committed_install(tmp_path):
    site = make_site(tmp_path)
    tx = EnvironmentTransaction(site)
    stage = Path(tx.prepare())
    (stage / "new").write_text("validated")
    tx.promote()
    tx.data["phase"] = "committed"
    tx._write()  # Simulate process crash after commit, before cleanup.
    assert EnvironmentTransaction(site).recover()
    assert (site / "new").read_text() == "validated"
    assert (site / "old.txt").read_text() == "original"
    assert not list(tmp_path.glob(".xtts-torch-*-*"))


def test_different_journal_tokens_are_rejected(tmp_path):
    site = make_site(tmp_path)
    tx = EnvironmentTransaction(site)
    tx.journal.write_text(
        json.dumps(
            {
                "site": site.name,
                "stage": ".xtts-torch-stage-" + "a" * 32,
                "backup": ".xtts-torch-backup-" + "b" * 32,
                "had_site": True,
                "phase": "prepared",
            }
        )
    )
    with pytest.raises(RuntimeError, match="журнал"):
        tx.recover()


def test_all_environment_writers_respect_shared_lock(tmp_path, monkeypatch):
    import engine.install_lock as lock_module
    from engine.env_core import diagnostics, llama_setup, rvc_setup, torch_setup

    lock = InstallLock(tmp_path / "shared.lock")
    monkeypatch.setattr(lock_module, "INSTALL_LOCK", lock)
    assert lock.acquire("other operation")
    try:
        for operation in (
            lambda: torch_setup.install_torch(variant="cpu"),
            torch_setup.uninstall_torch,
            torch_setup.clean_torch_cache,
            rvc_setup.install_rvc,
            rvc_setup.uninstall_rvc,
            llama_setup.install_llama_cpp,
            llama_setup.uninstall_llama_cpp,
            diagnostics.run_error_recovery,
            diagnostics.scan_for_garbage,
            diagnostics.clean_pip_download_cache,
        ):
            with pytest.raises(RuntimeError, match="другая установка"):
                operation()
    finally:
        lock.release()


def test_legacy_diagnostic_script_does_not_mutate_target_outside_lock():
    root = Path(__file__).resolve().parents[1]
    text = (root / "XTTS_DIAG.bat").read_text(encoding="utf-8")
    repair = text.split(":REPAIR\n", 1)[1].split("goto MAIN", 1)[0]
    assert "-m pip install" not in repair
    assert 'mkdir "%SITE_PACKAGES%"' not in text
    assert "Настройки" in repair
