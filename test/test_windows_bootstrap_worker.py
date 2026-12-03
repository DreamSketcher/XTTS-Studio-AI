"""Real Windows PowerShell worker against a local controlled HTTP server.

No external downloads or GUI automation: these tests run on the Windows CI job.
"""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from test_resumable_download import server  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell 5.1 required")


def run_worker(tmp_path, url, data, digest=None):
    source = (ROOT / "bootstrap_runtime.ps1").read_text(encoding="utf-8-sig")
    worker = source[
        source.index("$worker = {") : source.index("\n}\n\ntry {", source.index("$worker = {")) + 2
    ]
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"  # noqa: E731
    script = tmp_path / "test-worker.ps1"
    text = (
        worker
        + "\n"
        + (
            "@(& $worker {directory} {runtime} {url} {digest} {size} {control}) "
            "| ConvertTo-Json -Compress -Depth 4\n"
        ).format(
            directory=quote(tmp_path),
            runtime=quote(tmp_path / "runtime"),
            url=quote(url),
            digest=quote(digest or hashlib.sha256(data).hexdigest()),
            size=len(data),
            control=quote(tmp_path / "pause"),
        )
    )
    script.write_text(text, encoding="utf-8-sig")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    events = json.loads(result.stdout)
    return events if isinstance(events, list) else [events]


def test_bootstrap_powershell_syntax():
    path = str(ROOT / "bootstrap_runtime.ps1").replace("'", "''")
    script = (
        "$tokens=$null;$errors=$null;"
        f"[System.Management.Automation.Language.Parser]::ParseFile('{path}',[ref]$tokens,[ref]$errors) | Out-Null;"
        "if ($errors.Count) { $errors | Out-String | Write-Error; exit 1 }"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_bootstrap_worker_resumes_and_validates_range(server, tmp_path):
    url, data, state = server
    part = tmp_path / ".runtime-python-3.11.18.tar.gz.part"
    part.write_bytes(data[:300000])
    events = run_worker(tmp_path, url, data)
    assert state["requests"] == ["bytes=300000-"]
    assert part.read_bytes() == data
    assert any(event["Phase"] == "verify" for event in events)
    assert any(event["Phase"] == "extract" for event in events), events[-1]["Message"]
    # Data is deliberately not a tar archive: extraction must fail safely.
    assert events[-1]["Phase"] == "error"
    assert not (tmp_path / "runtime").exists()


def test_bootstrap_worker_ignored_range_and_hash_rejection(server, tmp_path):
    url, data, state = server
    state["mode"] = "ignore"
    part = tmp_path / ".runtime-python-3.11.18.tar.gz.part"
    part.write_bytes(b"invalid")
    events = run_worker(tmp_path, url, data, digest="0" * 64)
    assert events[-1]["Phase"] == "error"
    assert "SHA-256" in events[-1]["Message"], events[-1]["Message"]
    assert not part.exists(), events
    assert not (tmp_path / "runtime").exists()


def test_bootstrap_worker_pause_keeps_existing_data(server, tmp_path):
    url, data, state = server
    part = tmp_path / ".runtime-python-3.11.18.tar.gz.part"
    part.write_bytes(data[:100])
    (tmp_path / "pause").touch()
    events = run_worker(tmp_path, url, data)
    assert events[-1]["Phase"] == "paused"
    assert part.read_bytes() == data[:100]
    assert state["requests"] == ["bytes=100-"]
