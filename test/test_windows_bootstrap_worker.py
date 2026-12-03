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


def test_bootstrap_worker_installs_and_checks_candidate(server, tmp_path):
    import io
    import tarfile

    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    assert csc.is_file()
    stub_source = tmp_path / "stub.cs"
    stub_source.write_text("class Stub { static int Main() { return 0; } }")
    stub_exe = tmp_path / "stub.exe"
    compiled = subprocess.run(
        [str(csc), "/nologo", f"/out:{stub_exe}", str(stub_source)], capture_output=True, text=True
    )
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    content = stub_exe.read_bytes()
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tf:
        info = tarfile.TarInfo("python/python.exe")
        info.size = len(content)
        tf.addfile(info, io.BytesIO(content))
    data = archive.getvalue()
    url, _, state = server
    state["data"] = data
    events = run_worker(tmp_path, url, data)
    assert events[-1]["Phase"] == "done", events[-1]["Message"]
    assert (tmp_path / "runtime/python.exe").read_bytes() == content
    assert not (tmp_path / ".runtime-python-3.11.18.tar.gz.part").exists()
    assert not list(tmp_path.glob(".runtime-stage-*"))


def test_windows_sharing_violation_is_distinguished_from_other_io_errors(tmp_path):
    import time

    lock = tmp_path / "lock"
    ready = tmp_path / "ready"
    quote = lambda x: "'" + str(x).replace("'", "''") + "'"  # noqa: E731
    script = tmp_path / "holder.ps1"
    script.write_text(
        f"$f=[IO.File]::Open({quote(lock)},[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None);"
        f"[IO.File]::WriteAllText({quote(ready)},'ready'); Start-Sleep -Seconds 60; $f.Dispose()",
        encoding="utf-8-sig",
    )
    holder = subprocess.Popen(["powershell.exe", "-NoProfile", "-File", str(script)])
    try:
        deadline = time.monotonic() + 15
        while not ready.exists() and time.monotonic() < deadline and holder.poll() is None:
            time.sleep(0.05)
        assert ready.exists()
        code = (
            f"try {{ [IO.File]::Open({quote(lock)},[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None) | Out-Null; exit 2 }} "
            "catch { $cause=$_.Exception; while ($cause.InnerException) { $cause=$cause.InnerException }; "
            "if ($cause -is [IO.IOException] -and (($cause.HResult -band 0xFFFF) -in @(32,33))) { exit 0 }; exit 3 }"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", code],
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        holder.terminate()
        holder.wait(timeout=10)


def test_bootstrap_reports_candidate_failure_and_keeps_live_runtime_absent(server, tmp_path):
    import io
    import tarfile

    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    source = tmp_path / "failed.cs"
    source.write_text(
        'class Stub { static int Main() { System.Console.Error.WriteLine("synthetic missing library"); return 7; } }'
    )
    executable = tmp_path / "failed.exe"
    result = subprocess.run(
        [str(csc), "/nologo", f"/out:{executable}", str(source)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
    content = executable.read_bytes()
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tf:
        info = tarfile.TarInfo("python/python.exe")
        info.size = len(content)
        tf.addfile(info, io.BytesIO(content))
    url, _, state = server
    state["data"] = archive.getvalue()
    events = run_worker(tmp_path, url, state["data"])
    assert events[-1]["Phase"] == "error"
    message = events[-1]["Message"]
    assert "7" in message and "synthetic missing library" in message, message
    assert events[-1]["Detail"]
    assert not (tmp_path / "runtime").exists()
