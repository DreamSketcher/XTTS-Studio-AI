"""Platform-aware FFmpeg selection without downloads or system changes."""

import os
from pathlib import Path
from types import SimpleNamespace

from engine.audio_tools import configure_pydub, resolve_audio_tools


def test_windows_keeps_original_portable_paths(tmp_path):
    ffmpeg, ffprobe, folder = resolve_audio_tools(tmp_path, platform="win32")
    assert ffmpeg == str(tmp_path / "ffmpeg" / "bin" / "ffmpeg.exe")
    assert ffprobe == str(tmp_path / "ffmpeg" / "bin" / "ffprobe.exe")
    assert folder == str(tmp_path / "ffmpeg" / "bin")


def test_posix_prefers_complete_executable_bundle(tmp_path):
    folder = tmp_path / "ffmpeg" / "bin"
    folder.mkdir(parents=True)
    for name in ("ffmpeg", "ffprobe"):
        exe = folder / name
        exe.write_text("fixture")
        exe.chmod(0o755)
    ffmpeg, ffprobe, found = resolve_audio_tools(tmp_path, platform="linux", search_path="")
    assert (ffmpeg, ffprobe, found) == (
        str(folder / "ffmpeg"),
        str(folder / "ffprobe"),
        str(folder),
    )


def test_posix_incomplete_bundle_uses_system_pair(tmp_path):
    folder = tmp_path / "ffmpeg" / "bin"
    folder.mkdir(parents=True)
    (folder / "ffmpeg").write_text("fixture")
    (folder / "ffmpeg").chmod(0o755)
    system = tmp_path / "system"
    system.mkdir()
    for name in ("ffmpeg", "ffprobe"):
        exe = system / name
        exe.write_text("fixture")
        exe.chmod(0o755)
    ffmpeg, ffprobe, found = resolve_audio_tools(
        tmp_path, platform="darwin", search_path=str(system)
    )
    assert (ffmpeg, ffprobe, found) == (str(system / "ffmpeg"), str(system / "ffprobe"), None)


def test_missing_unix_tools_are_not_forced_to_windows_paths(tmp_path):
    assert resolve_audio_tools(tmp_path, platform="linux", search_path="") == (
        "ffmpeg",
        "ffprobe",
        None,
    )


def test_configure_does_not_duplicate_bundled_path(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "engine.audio_tools.resolve_audio_tools", lambda _: ("mpeg", "probe", str(tmp_path))
    )
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path), "other"]))
    segment = SimpleNamespace()
    assert configure_pydub(segment, tmp_path) == ("mpeg", "probe")
    assert segment.converter == "mpeg" and segment.ffprobe == "probe"
    assert os.environ["PATH"].split(os.pathsep).count(str(tmp_path)) == 1
