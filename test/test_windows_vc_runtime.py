from pathlib import Path

from engine import windows_vc_runtime as runtime


def test_non_windows_is_not_checked(tmp_path):
    assert runtime.missing_runtime(tmp_path, platform="linux") == []


def test_missing_dlls_checked_only_in_trusted_directories(tmp_path):
    site = tmp_path / "site"
    system = tmp_path / "System32"
    executable = tmp_path / "runtime" / "python.exe"
    executable.parent.mkdir()
    system.mkdir()
    (system / "msvcp140.dll").touch()
    (executable.parent / "vcruntime140.dll").touch()
    untrusted = tmp_path / "untrusted"
    untrusted.mkdir()
    (untrusted / "vcruntime140_1.dll").touch()
    examined = []
    missing = runtime.missing_runtime(
        site,
        platform="win32",
        system_dir=system,
        executable=executable,
        loadable=lambda path: examined.append(path) or True,
    )
    assert missing == ["vcruntime140_1.dll"]
    assert set(examined) == {system / "msvcp140.dll", executable.parent / "vcruntime140.dll"}
    assert all(untrusted not in path.parents for path in examined)


def test_load_failure_is_reported_and_torch_local_fallback_works(tmp_path):
    system = tmp_path / "system"
    site = tmp_path / "site"
    lib = site / "torch" / "lib"
    system.mkdir()
    lib.mkdir(parents=True)
    for name in runtime.REQUIRED:
        (system / name).touch()
    (lib / "msvcp140.dll").touch()
    missing = runtime.missing_runtime(
        site,
        platform="win32",
        system_dir=system,
        executable=tmp_path / "python.exe",
        loadable=lambda path: path != system / "vcruntime140_1.dll",
    )
    assert missing == ["vcruntime140_1.dll"]


def test_torch_error_hint_is_conditional():
    error = 'OSError: [WinError 126] Error loading "torch\\lib\\c10.dll" or one of its dependencies'
    assert runtime.OFFICIAL_URL in runtime.torch_dll_hint(error)
    assert "не единственная" in runtime.torch_dll_hint(error)
    assert not runtime.torch_dll_hint("ModuleNotFoundError: No module named torch")
    assert not runtime.torch_dll_hint("[WinError 126] Error loading unrelated.dll")


def test_real_windows_system_directory_and_load_when_available():
    import sys
    import pytest

    if sys.platform != "win32":
        pytest.skip("requires Windows")
    system = runtime._system_directory()
    assert system.is_dir()
    # Some Windows environments may not have the redistributable; verify the
    # loader on the known system kernel rather than assuming it is installed.
    assert runtime._loadable(system / "kernel32.dll")
