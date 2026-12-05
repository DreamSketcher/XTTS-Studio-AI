"""The source launchers fail clearly and never install packages silently."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell launchers")


@pytest.fixture
def fake_python(tmp_path):
    path = tmp_path / "fake-python"
    path.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$*" >> "$TEST_LOG"\n'
        'if [ "$1" = "-c" ] && [ "$2" = "import tkinter" ] && [ "${FAIL_TK:-0}" = 1 ]; then exit 1; fi\n'
        'if [ "$1" = "-m" ] && [ "${FAIL_PIP:-0}" = 1 ]; then exit 1; fi\n'
        "exit 0\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def launch(tmp_path, fake_python, launcher="Start_XTTS.sh", **env):
    environ = dict(
        os.environ, XTTS_PYTHON=str(fake_python), TEST_LOG=str(tmp_path / "calls"), **env
    )
    return subprocess.run(
        [str(ROOT / launcher), "--test-argument"], env=environ, text=True, capture_output=True
    )


def test_shell_and_finder_launchers_use_selected_python_without_installing(tmp_path, fake_python):
    for launcher in ("Start_XTTS.sh", "Start_XTTS.command"):
        result = launch(tmp_path, fake_python, launcher)
        assert result.returncode == 0, result.stderr
    calls = (tmp_path / "calls").read_text(encoding="utf-8").splitlines()
    assert len(calls) == 8
    assert sum("gui.py --test-argument" in line for line in calls) == 2
    assert not any("install" in line for line in calls)


def test_missing_tk_interrupted_before_gui(tmp_path, fake_python):
    result = launch(tmp_path, fake_python, FAIL_TK="1")
    assert result.returncode != 0 and "tkinter is missing" in result.stderr
    assert "gui.py" not in (tmp_path / "calls").read_text(encoding="utf-8")


def test_missing_pip_interrupted_before_gui(tmp_path, fake_python):
    result = launch(tmp_path, fake_python, FAIL_PIP="1")
    assert result.returncode != 0 and "pip is missing" in result.stderr
    assert "gui.py" not in (tmp_path / "calls").read_text(encoding="utf-8")
