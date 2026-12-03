"""Prevent confusing the signed update payload with a complete first install."""

from pathlib import Path

from tools.inject_archive_metadata import DEFAULT_ARCHIVE_URL
from tools.rebuild_release_files import included

ROOT = Path(__file__).resolve().parents[1]


def test_release_publishes_update_name_and_signed_url_together():
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "XTTS-Studio-update.zip" in workflow
    assert "XTTS-Studio-portable.zip" not in workflow
    assert DEFAULT_ARCHIVE_URL.endswith("/XTTS-Studio-update.zip")
    assert (ROOT / "docs/workflows/release.yml").read_text(encoding="utf-8").count(
        "XTTS-Studio-update.zip"
    ) >= 3


def test_launch_diagnostics_is_in_update_payload_without_system_python_fallback():
    assert included("Start_XTTS.bat")
    assert included("bootstrap_runtime.ps1")
    data = (ROOT / "Start_XTTS.bat").read_bytes()
    assert b"\r\n" in data
    text = data.decode("ascii")
    assert 'if exist "%~dp0python\\runtime\\python.exe" goto launch' in text
    assert "call :bootstrap" in text
    assert "if errorlevel 11 goto bootstrap_reported" in text
    assert "if errorlevel 10 goto bootstrap_cancelled" in text
    assert "if errorlevel 1 goto bootstrap_failed" in text
    assert 'if not exist "%~dp0python\\runtime\\python.exe" goto missing_runtime' in text
    assert 'if not exist "%~dp0gui.py" goto missing_gui' in text
    assert '"%~dp0python\\runtime\\python.exe" -u "%~dp0gui.py"' in text
    assert "Do not copy a system python.exe" in text


def test_install_docs_distinguish_old_update_from_full_multivolume():
    for name in (
        "README.md",
        "README.ru.md",
        "docs/DOCUMENTATION.EN.md",
        "docs/DOCUMENTATION.RU.md",
    ):
        text = (ROOT / name).read_text(encoding="utf-8")
        for marker in ("XTTS.Studio.7z.001", "XTTS.Studio.7z.002", "XTTS-Studio-update.zip"):
            assert marker in text


def test_manifest_check_fails_if_new_runtime_code_is_missing(tmp_path, monkeypatch, capsys):
    import json
    import sys
    import pytest
    from tools import rebuild_release_files as rebuild

    manifest = tmp_path / "version.json"
    manifest.write_text(json.dumps({"files": ["gui.py"]}), encoding="utf-8")
    (tmp_path / "gui.py").touch()
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine" / "new_module.py").touch()
    monkeypatch.setattr(rebuild, "ROOT", tmp_path)
    monkeypatch.setattr(rebuild, "MANIFEST", manifest)
    monkeypatch.setattr(rebuild, "git_paths", lambda: ["gui.py", "engine/new_module.py"])
    monkeypatch.setattr(sys, "argv", ["rebuild_release_files.py", "--check"])
    before = manifest.read_bytes()
    with pytest.raises(SystemExit, match="engine/new_module.py"):
        rebuild.main()
    assert manifest.read_bytes() == before
    manifest.write_text(json.dumps({"files": ["gui.py", "engine/new_module.py"]}))
    rebuild.main()
    assert "манифесте" in capsys.readouterr().out


def test_runtime_bootstrap_checks_consent_digest_and_existing_runtime():
    script = (ROOT / "bootstrap_runtime.ps1").read_text(encoding="utf-8")
    # The worker is defined above the consent dialog, but invoked only afterward.
    assert script.index("DialogResult]::Yes") < script.index("$form.Add_Shown")
    assert "AddRange([long]$offset)" in script
    assert "Content-Range" in script
    assert "FileShare]::None" in script
    assert "InnerException" in script and "@(32, 33)" in script
    assert script.index("if ((Get-ArchiveSha256 $archive)") < script.index("Invoke-Checked $tar @")
    assert script.index("if ((Get-ArchiveSha256 $archive)") < script.index(
        "Invoke-Checked $candidateExe @"
    )
    assert script.count("Test-Path -LiteralPath $runtime") >= 3
    assert "refusing to overwrite" in script
    assert "75CB501DC11C7B55C6B447C58E4910BCE5B1F609F1017328B4F3A858DFAF5428" in script
    assert "tkinter.Tk()" in script and "import sys, struct, tkinter, pip" in script


def test_launcher_is_windows_x64_gui_and_bootstraps_missing_python():
    import struct

    data = (ROOT / "XTTS Studio.exe").read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    assert data[:2] == b"MZ" and data[pe : pe + 4] == b"PE\0\0"
    assert struct.unpack_from("<H", data, pe + 4)[0] == 0x8664
    assert struct.unpack_from("<H", data, pe + 24 + 68)[0] == 2
    source = (ROOT / "launcher/launcher.c").read_text(encoding="utf-8")
    assert "GetSystemDirectoryW" in source and "CreateProcessW" in source
    assert "bootstrap_runtime.ps1" in source and "if (!exists(python))" in source
    assert source.index("if (!exists(python))") < source.index(
        "run_process(ps, cmd, root, log, &error)"
    )
    assert "run_process(python, cmd, root, log, &error)" in source
    assert "launcher_output.log" in source and "report_failure" in source
    assert "result == 10 || result == 11" in source
