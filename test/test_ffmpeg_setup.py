import gzip
import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from engine import ffmpeg_setup
from engine.install_lock import InstallLock


@pytest.fixture
def fake_install(tmp_path, monkeypatch):
    target = tmp_path / "ffmpeg" / "bin"
    monkeypatch.setattr(ffmpeg_setup, "BIN", target)
    monkeypatch.setattr(ffmpeg_setup, "DOWNLOADS", tmp_path / "downloads")
    monkeypatch.setattr("engine.install_lock.INSTALL_LOCK", InstallLock(str(tmp_path / "lock")))
    files = {"ffmpeg": b"ffmpeg-test", "ffprobe": b"ffprobe-test"}
    data = {name: gzip.compress(content, mtime=0) for name, content in files.items()}
    assets = tuple(
        (name, len(data[name]), hashlib.sha256(data[name]).hexdigest(), len(content))
        for name, content in files.items()
    )
    monkeypatch.setattr(ffmpeg_setup, "ASSETS", assets)
    monkeypatch.setattr(ffmpeg_setup, "TOTAL_SIZE", sum(a[1] for a in assets))

    def urlopen(request, **kwargs):
        return io.BytesIO(data[request.full_url.rsplit("/", 1)[-1].split("-")[0]])

    monkeypatch.setattr("engine.resumable_download.urllib.request.urlopen", urlopen)
    return target


def test_ffmpeg_download_checks_and_promotes_both_files(fake_install, monkeypatch, tmp_path):
    checked = []

    def verify(target):
        target = Path(target)
        checked.append(target)
        assert (target / "ffmpeg.exe").read_bytes() == b"ffmpeg-test"
        assert (target / "ffprobe.exe").read_bytes() == b"ffprobe-test"

    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", verify)
    assert ffmpeg_setup.install_ffmpeg()
    assert checked[0] != fake_install and checked[1] == fake_install
    assert not (tmp_path / "escape.txt").exists()


def test_ffmpeg_rejects_wrong_hash_and_preserves_old_files(fake_install, monkeypatch):
    fake_install.mkdir(parents=True)
    (fake_install / "ffmpeg.exe").write_bytes(b"previous")
    broken = list(ffmpeg_setup.ASSETS)
    broken[0] = (broken[0][0], broken[0][1], "0" * 64, broken[0][3])
    monkeypatch.setattr(ffmpeg_setup, "ASSETS", tuple(broken))
    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", lambda *args: pytest.fail("must not verify"))
    with pytest.raises(RuntimeError, match="SHA-256"):
        ffmpeg_setup.install_ffmpeg()
    assert (fake_install / "ffmpeg.exe").read_bytes() == b"previous"
    assert not (fake_install / "ffprobe.exe").exists()


def test_ffmpeg_failure_after_promotion_rolls_back(fake_install, monkeypatch):
    fake_install.mkdir(parents=True)
    (fake_install / "ffmpeg.exe").write_bytes(b"previous")
    checks = []

    def verify(path):
        checks.append(path)
        if len(checks) == 2:
            raise RuntimeError("cannot run")

    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", verify)
    with pytest.raises(RuntimeError, match="cannot run"):
        ffmpeg_setup.install_ffmpeg()
    assert (fake_install / "ffmpeg.exe").read_bytes() == b"previous"
    assert not (fake_install / "ffprobe.exe").exists()


def _ffmpeg_guard(monkeypatch, accepted, statuses):
    import ast
    import sys
    import types
    from unittest.mock import MagicMock

    source = Path("gui.py").read_text(encoding="utf-8")
    function = next(
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == "_ensure_ffmpeg_before_startup"
    )
    tk = types.ModuleType("tkinter")
    tk.Tk = MagicMock()
    tk.messagebox = types.SimpleNamespace(askyesno=lambda *args, **kwargs: accepted)
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setattr(ffmpeg_setup, "ffmpeg_status", lambda: next(statuses))
    installs = []
    ns = {
        "sys": types.SimpleNamespace(platform="win32"),
        "OPEN_UPDATES_ON_STARTUP": False,
        "_show_startup_recovery_window": lambda *args, **kwargs: installs.append((args, kwargs)),
        "_startup_dependency_failure": lambda message: (_ for _ in ()).throw(RuntimeError(message)),
    }
    exec(
        compile(
            ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])),
            "gui.py",
            "exec",
        ),
        ns,
    )
    return ns[function.name], installs


def test_ffmpeg_refusal_continues_without_install(monkeypatch):
    guard, calls = _ffmpeg_guard(monkeypatch, False, iter([False]))
    guard()
    assert not calls


def test_ffmpeg_consent_verifies_after_install(monkeypatch):
    guard, calls = _ffmpeg_guard(monkeypatch, True, iter([False, True]))
    guard()
    assert calls[0][1]["ffmpeg_install"] is True


def test_ffmpeg_failed_install_stops_startup(monkeypatch):
    guard, calls = _ffmpeg_guard(monkeypatch, True, iter([False, False]))
    with pytest.raises(RuntimeError, match="FFmpeg"):
        guard()
    assert len(calls) == 1


def test_throttled_progress_displays_speed_and_always_reports_complete():
    now = [0.0]
    output = []
    progress = ffmpeg_setup._Progress(output.append, 100, lambda: now[0])
    progress.report(0)
    for i in range(1, 90):
        now[0] += 0.001
        progress.report(i)
    assert len(output) == 1
    now[0] = 0.3
    progress.report(90)
    assert len(output) == 2
    assert "МиБ/с" in output[-1] and "осталось" in output[-1]
    progress.report(100)
    assert len(output) == 3 and "100 / 100 байт" in output[-1]


def test_ffmpeg_files_use_less_than_third_of_old_archive():
    assert ffmpeg_setup.TOTAL_SIZE == 59102951
    assert ffmpeg_setup.TOTAL_SIZE < ffmpeg_setup.LEGACY_SIZE / 3
    assert len(ffmpeg_setup.ASSETS) == 2


def test_extract_rejects_wrong_decompressed_size(tmp_path):
    archive = tmp_path / "bad.gz"
    archive.write_bytes(gzip.compress(b"123456789"))
    with pytest.raises(RuntimeError, match="больше ожидаемого"):
        ffmpeg_setup._extract_gzip(archive, tmp_path / "ffmpeg.exe", 4, None)
    with pytest.raises(RuntimeError, match="Неверный размер"):
        ffmpeg_setup._extract_gzip(archive, tmp_path / "ffmpeg.exe", 99, None)


def test_nearly_finished_old_archive_is_reused(fake_install, monkeypatch):
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as z:
        z.writestr("release/bin/ffmpeg.exe", b"ffmpeg-test")
        z.writestr("release/bin/ffprobe.exe", b"ffprobe-test")
        z.writestr("../../escape.txt", b"no")
    old = body.getvalue()
    monkeypatch.setattr(ffmpeg_setup, "LEGACY_SIZE", len(old))
    monkeypatch.setattr(ffmpeg_setup, "LEGACY_SHA256", hashlib.sha256(old).hexdigest())
    partial = ffmpeg_setup._legacy_part()
    partial.parent.mkdir(parents=True)
    partial.write_bytes(old)
    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", lambda path: None)
    monkeypatch.setattr(
        "engine.resumable_download.urllib.request.urlopen",
        lambda *args, **kwargs: pytest.fail("already downloaded"),
    )
    assert ffmpeg_setup.install_ffmpeg()
    assert (fake_install / "ffmpeg.exe").read_bytes() == b"ffmpeg-test"
    assert not partial.exists()


def test_server_ignores_old_range_switches_to_new_and_preserves_partial(fake_install, monkeypatch):
    monkeypatch.setattr(ffmpeg_setup, "LEGACY_SIZE", 100)
    partial = ffmpeg_setup._legacy_part()
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"x" * 99)
    old_urlopen = __import__("urllib.request", fromlist=["urlopen"]).urlopen

    def urlopen(request, **kwargs):
        if request.full_url == ffmpeg_setup.LEGACY_URL:
            return io.BytesIO(b"not a range response")
        return old_urlopen(request, **kwargs)

    monkeypatch.setattr("engine.resumable_download.urllib.request.urlopen", urlopen)
    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", lambda path: None)
    output = []
    assert ffmpeg_setup.install_ffmpeg(progress_cb=output.append)
    assert partial.read_bytes() == b"x" * 99
    assert any("Старый архив сохранён" in line for line in output)
    assert (fake_install / "ffprobe.exe").read_bytes() == b"ffprobe-test"


def test_unfinished_small_old_partial_is_preserved(fake_install, monkeypatch):
    monkeypatch.setattr(ffmpeg_setup, "LEGACY_SIZE", 1000)
    partial = ffmpeg_setup._legacy_part()
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"x")
    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", lambda path: None)
    assert ffmpeg_setup.install_ffmpeg()
    assert partial.read_bytes() == b"x"


def test_keeps_both_downloads_after_failed_verification(fake_install, monkeypatch):
    monkeypatch.setattr(
        ffmpeg_setup,
        "verify_ffmpeg",
        lambda path: (_ for _ in ()).throw(RuntimeError("bad binary")),
    )
    with pytest.raises(RuntimeError, match="bad binary"):
        ffmpeg_setup.install_ffmpeg()
    assert all(
        ffmpeg_setup._asset_part(name, digest).exists()
        for name, _, digest, _ in ffmpeg_setup.ASSETS
    )
    assert not fake_install.exists()


def test_compares_remaining_bytes_of_both_choices(fake_install, monkeypatch):
    monkeypatch.setattr(ffmpeg_setup, "LEGACY_SIZE", 1000)
    legacy = ffmpeg_setup._legacy_part()
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"x" * (1000 - ffmpeg_setup.TOTAL_SIZE + 1))
    assert ffmpeg_setup._use_legacy_partial()
    name, _, digest, _ = ffmpeg_setup.ASSETS[0]
    ffmpeg_setup._asset_part(name, digest).write_bytes(b"x" * (ffmpeg_setup.ASSETS[0][1] - 1))
    assert not ffmpeg_setup._use_legacy_partial()


def test_interrupted_second_asset_resumes_without_redownloading_first(fake_install, monkeypatch):
    files = {"ffmpeg": b"ffmpeg-test", "ffprobe": b"ffprobe-test"}
    data = {name: gzip.compress(content, mtime=0) for name, content in files.items()}
    requests = []
    interrupted = [False]

    class Response(io.BytesIO):
        def __init__(self, content, status, headers):
            super().__init__(content)
            self.status, self.headers = status, headers

    def urlopen(request, **kwargs):
        name = request.full_url.rsplit("/", 1)[-1].split("-")[0]
        offset_header = request.get_header("Range")
        requests.append((name, offset_header))
        offset = int(offset_header[6:-1]) if offset_header else 0
        payload = data[name]
        if name == "ffprobe" and not interrupted[0]:
            interrupted[0] = True
            return Response(payload[: len(payload) // 2], 200, {})
        if offset:
            return Response(
                payload[offset:],
                206,
                {"Content-Range": f"bytes {offset}-{len(payload)-1}/{len(payload)}"},
            )
        return Response(payload, 200, {})

    monkeypatch.setattr("engine.resumable_download.urllib.request.urlopen", urlopen)
    monkeypatch.setattr(ffmpeg_setup, "verify_ffmpeg", lambda path: None)
    with pytest.raises(EOFError):
        ffmpeg_setup.install_ffmpeg()
    assert not fake_install.exists()
    assert ffmpeg_setup.install_ffmpeg()
    assert [name for name, _ in requests].count("ffmpeg") == 1
    assert requests[-1][0] == "ffprobe" and requests[-1][1].startswith("bytes=")
    assert (fake_install / "ffprobe.exe").read_bytes() == files["ffprobe"]


def test_progress_speed_does_not_count_cached_bytes_and_restarts_on_ignored_range():
    now, output = [0.0], []
    progress = ffmpeg_setup._Progress(output.append, 20 * 1048576, lambda: now[0])
    progress.rebase(10 * 1048576)
    assert "0.00 МиБ/с" in output[-1]
    now[0] = 1.0
    progress.report(11 * 1048576)
    assert "1.00 МиБ/с" in output[-1]
    now[0] = 1.1
    progress.report(1048576)
    assert "0.00 МиБ/с" in output[-1]
    now[0] = 2.1
    progress.report(2 * 1048576)
    assert "1.00 МиБ/с" in output[-1]
