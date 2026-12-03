"""Exercise the real GUI-subsystem launcher with disposable failing processes."""

import ctypes
import os
import shutil
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows launcher required")


def _copy_launcher(tmp_path):
    executable = tmp_path / "XTTS Studio.exe"
    shutil.copy2(ROOT / "XTTS Studio.exe", executable)
    (tmp_path / "gui.py").write_text("# test\n")
    return executable


def _wait_for_error_and_close(process):
    user32 = ctypes.windll.user32
    enum_callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_callback, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    deadline = time.monotonic() + 25
    found = []

    @enum_callback
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == process.pid and user32.IsWindowVisible(hwnd):
            text = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, text, len(text))
            if "XTTS Studio" in text.value:
                found.append(text.value)
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        return True

    while time.monotonic() < deadline and process.poll() is None and not found:
        user32.EnumWindows(visit, 0)
        time.sleep(0.1)
    if not found:
        process.kill()
        process.wait(timeout=5)
        pytest.fail("Launcher did not show an error dialog")
    assert process.wait(timeout=10) != 0
    return found[0]


def test_launcher_reports_silent_bootstrap_crash_and_logs_output(tmp_path):
    executable = _copy_launcher(tmp_path)
    (tmp_path / "bootstrap_runtime.ps1").write_text("throw 'synthetic bootstrap failure'\n")
    process = subprocess.Popen([str(executable)], cwd=tmp_path)
    assert "ошибка" in _wait_for_error_and_close(process).lower()
    assert b"synthetic bootstrap failure" in (tmp_path / "logs/launcher_output.log").read_bytes()


def test_launcher_does_not_report_user_decline_as_error(tmp_path):
    executable = _copy_launcher(tmp_path)
    (tmp_path / "bootstrap_runtime.ps1").write_text("exit 10\n")
    process = subprocess.Popen([str(executable)], cwd=tmp_path)
    try:
        assert process.wait(timeout=15) != 0
    finally:
        if process.poll() is None:
            process.kill()


def test_launcher_reports_python_exit_and_captures_stderr(tmp_path):
    executable = _copy_launcher(tmp_path)
    directory = tmp_path / "python/runtime"
    directory.mkdir(parents=True)
    source = tmp_path / "fail.cs"
    source.write_text(
        'class Stub { static int Main() { System.Console.Error.WriteLine("synthetic gui failure"); return 7; } }'
    )
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    built = subprocess.run(
        [str(csc), "/nologo", f"/out:{directory / 'python.exe'}", str(source)],
        capture_output=True,
        text=True,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    process = subprocess.Popen([str(executable)], cwd=tmp_path)
    assert "ошибка" in _wait_for_error_and_close(process).lower()
    assert b"synthetic gui failure" in (tmp_path / "logs/launcher_output.log").read_bytes()


@pytest.mark.parametrize(
    "bootstrap,expected_code,expected_text",
    [
        ("exit 10", 0, "cancelled"),
        ("exit 11", 1, "reported an error"),
        ("throw 'synthetic bootstrap failure'", 1, "stopped unexpectedly"),
    ],
)
def test_batch_reports_bootstrap_result_without_launching_partial_runtime(
    tmp_path, bootstrap, expected_code, expected_text
):
    batch = tmp_path / "Start_XTTS.bat"
    shutil.copy2(ROOT / "Start_XTTS.bat", batch)
    (tmp_path / "gui.py").write_text("# test\n")
    (tmp_path / "bootstrap_runtime.ps1").write_text(bootstrap)
    result = subprocess.run(
        ["cmd.exe", "/c", str(batch)],
        cwd=tmp_path,
        input="",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert result.returncode == expected_code, result.stdout + result.stderr
    assert expected_text in result.stdout


def test_batch_never_launches_runtime_created_by_failed_setup(tmp_path):
    batch = tmp_path / "Start_XTTS.bat"
    shutil.copy2(ROOT / "Start_XTTS.bat", batch)
    (tmp_path / "gui.py").write_text("# test\n")
    (tmp_path / "bootstrap_runtime.ps1").write_text(
        "New-Item -Type Directory -Force -Path 'python/runtime' | Out-Null; "
        "[IO.File]::WriteAllText((Join-Path (Get-Location) 'python/runtime/python.exe'), 'invalid'); exit 11"
    )
    result = subprocess.run(
        ["cmd.exe", "/c", str(batch)],
        cwd=tmp_path,
        input="",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert result.returncode == 1
    assert "reported an error" in result.stdout
    assert "not a valid" not in result.stderr.lower()
