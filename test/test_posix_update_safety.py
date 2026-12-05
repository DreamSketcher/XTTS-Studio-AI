"""Do not install the Windows release payload into experimental POSIX builds."""

from pathlib import Path

from engine import updater


def test_release_channel_platform_matrix():
    assert updater._release_updates_supported(platform="win32")
    assert not updater._release_updates_supported(platform="linux")
    assert not updater._release_updates_supported(platform="darwin")


def test_check_and_apply_are_blocked_without_touching_network_or_files(tmp_path, monkeypatch):
    marker = tmp_path / "keep.py"
    marker.write_text("original", encoding="utf-8")
    monkeypatch.setattr(updater, "_release_updates_supported", lambda: False)
    monkeypatch.setattr(updater, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(updater, "STAGING_DIR", str(tmp_path / "stage"))
    monkeypatch.setattr(updater, "BACKUP_DIR", str(tmp_path / "backup"))
    monkeypatch.setattr(updater, "LOCAL_VERSION_PATH", str(tmp_path / "version.json"))

    def fail_network(*args, **kwargs):
        raise AssertionError("unsupported platforms must not contact the update channel")

    monkeypatch.setattr(updater, "get_remote_version_info", fail_network)
    monkeypatch.setattr(updater, "_urlopen_with_retry", fail_network)
    result = updater.check_update()
    assert not result["available"] and "Linux/macOS" in result["error"]
    assert updater.apply_update(["keep.py"], {"keep.py": "0" * 64}) is False
    assert Path(marker).read_text(encoding="utf-8") == "original"
    assert not (tmp_path / "stage").exists() and not (tmp_path / "backup").exists()
