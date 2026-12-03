"""Тесты engine/xtts_engine.py — каталог файлов движка, статус, скачивание."""

import hashlib
import json
import os
import urllib.error

import pytest

import engine.xtts_engine as xe

# ── Фейковый движок в tmp_path ─────────────────────────────────────────────────

CONTENTS = {
    "model.pth": b"FAKE-MODEL-BYTES",
    "speakers_xtts.pth": b"FAKE-SPEAKERS-BYTES",
    "vocab.json": json.dumps(["a", "b", "c"]).encode("utf-8"),
    "config.json": json.dumps({"model": "xtts", "model_args": {"gpt_layers": 30}}).encode("utf-8"),
    "hash.md5": xe.OFFICIAL_MODEL_MD5.encode("ascii"),
}


def _fake_files():
    files = []
    for name, data in CONTENTS.items():
        entry = {"name": name, "size": len(data)}
        if name in ("model.pth", "speakers_xtts.pth"):
            entry["sha256"] = hashlib.sha256(data).hexdigest()
        if name == "vocab.json":
            entry["json"] = "vocab"
        elif name == "config.json":
            entry["json"] = "xtts_config"
        elif name == "hash.md5":
            entry["md5_file"] = xe.OFFICIAL_MODEL_MD5
        files.append(entry)
    return tuple(files)


@pytest.fixture
def fake_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(xe, "ENGINE_DIR", str(tmp_path))
    monkeypatch.setattr(xe, "ENGINE_FILES", _fake_files())
    monkeypatch.setattr(xe, "ENGINE_TOTAL_BYTES", sum(len(d) for d in CONTENTS.values()))
    return tmp_path


def _write_fake_engine(directory, names=None):
    for name, data in CONTENTS.items():
        if names and name not in names:
            continue
        with open(os.path.join(directory, name), "wb") as f:
            f.write(data)


# ── engine_status / engine_ready ──────────────────────────────────────────────


def test_engine_missing_when_empty(fake_engine):
    status = xe.engine_status()
    assert status["state"] == "missing"
    assert sorted(status["missing"]) == sorted(CONTENTS)
    assert xe.engine_ready() is False


def test_engine_partial_when_some_files(fake_engine):
    _write_fake_engine(fake_engine, names={"config.json", "vocab.json"})
    status = xe.engine_status()
    assert status["state"] == "partial"
    assert "model.pth" in status["missing"]
    assert "config.json" not in status["missing"]


def test_engine_ok_when_all_files(fake_engine):
    _write_fake_engine(fake_engine)
    assert xe.engine_ready() is True
    assert xe.engine_status()["state"] == "ok"
    assert xe.engine_status(deep=True)["state"] == "ok"


def test_engine_detects_size_mismatch(fake_engine):
    _write_fake_engine(fake_engine)
    with open(os.path.join(fake_engine, "model.pth"), "ab") as f:
        f.write(b"extra")
    status = xe.engine_status()
    assert "model.pth" in status["missing"]
    assert xe.engine_ready() is False


def test_engine_detects_sha256_corruption_in_deep_mode(fake_engine):
    _write_fake_engine(fake_engine)
    path = os.path.join(fake_engine, "model.pth")
    with open(path, "r+b") as f:
        f.write(b"X" * len(CONTENTS["model.pth"]))  # размер тот же, байты другие
    assert xe.engine_status()["state"] == "ok"  # быстрая проверка не хеширует
    deep = xe.engine_status(deep=True)
    assert deep["state"] == "partial"
    assert deep["missing"] == ["model.pth"]


def test_engine_rejects_config_that_is_not_xtts(fake_engine, tmp_path):
    _write_fake_engine(fake_engine)
    path = os.path.join(fake_engine, "config.json")
    with open(path, "wb") as f:
        f.write(json.dumps({"model": "tacotron"}).encode("utf-8"))  # чужой конфиг
    deep = xe.engine_status(deep=True)
    assert "config.json" in deep["missing"]


# ── Скачивание (фейковая сеть) ─────────────────────────────────────────────────


class _FakeRawResponse:
    def __init__(self, data: bytes, offset: int = 0, on_read=None):
        self._data = data
        self._pos = offset
        self.status = 206 if offset else 200
        self.headers = (
            {"Content-Range": f"bytes {offset}-{len(data)-1}/{len(data)}"} if offset else {}
        )
        self._on_read = on_read

    def read(self, n: int = -1) -> bytes:
        if self._pos >= len(self._data):
            return b""
        if self._on_read:
            self._on_read()
        step = n if (n and n > 0) else len(self._data)
        chunk = self._data[self._pos : self._pos + step]
        self._pos += len(chunk)
        return chunk

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


def _url_mapping(base_urls):
    mapping = {}
    for base in base_urls:
        for name, data in CONTENTS.items():
            mapping[base + name] = data
    return mapping


@pytest.fixture
def fake_net(monkeypatch):
    """Подменяет _open_url фейковой сетью; возвращает (calls, state)."""
    calls = []
    state = {"mapping": None, "on_read": None, "offsets": []}

    def fake_open(url, offset=0, timeout=30):
        calls.append((url, offset))
        state["offsets"].append(offset)
        mapping = state["mapping"]
        if mapping is None or url not in mapping:
            raise urllib.error.URLError(f"unknown url: {url}")
        return _FakeRawResponse(mapping[url], offset, on_read=state["on_read"])

    monkeypatch.setattr(xe, "_open_url", fake_open)
    monkeypatch.setattr(xe, "_RETRY_BACKOFF_SEC", 0)
    return calls, state


def test_download_engine_installs_all_files(fake_engine, fake_net, monkeypatch):
    calls, state = fake_net
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", ("https://fake-primary/", "https://fake-fallback/"))
    state["mapping"] = _url_mapping(xe.ENGINE_BASE_URLS)

    events = []
    result = xe.download_engine(progress_cb=events.append)

    assert result["ok"] is True, result
    assert xe.engine_ready() is True
    assert sorted(n for n in os.listdir(fake_engine) if n != ".download.lock") == sorted(CONTENTS)
    # нет .part остатков
    assert not any(n.endswith(".part") for n in os.listdir(fake_engine))
    # прогресс шёл по всем файлам и завершился stage=verify
    assert any(e.get("stage") == "verify" for e in events)


def test_download_engine_skips_valid_files(fake_engine, fake_net):
    calls, state = fake_net
    _write_fake_engine(fake_engine)
    state["mapping"] = {}  # сеть не должна дёргаться

    result = xe.download_engine()
    assert result["ok"] is True
    assert calls == []


def test_download_engine_falls_back_to_second_source(fake_engine, fake_net, monkeypatch):
    calls, state = fake_net
    bases = ("https://fake-primary/", "https://fake-fallback/")
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", bases)
    # первичный источник отдаёт искажённые байты model.pth, fallback — верные
    mapping = _url_mapping(bases)
    mapping[bases[0] + "model.pth"] = b"EVIL-BYTES-SAME-LEN!" + b"X" * (
        len(CONTENTS["model.pth"]) - len(b"EVIL-BYTES-SAME-LEN!")
    )
    state["mapping"] = mapping

    result = xe.download_engine()
    assert result["ok"] is True, result
    # fallback был задействован
    assert any(url.startswith(bases[1]) for url, _ in calls)


def test_download_engine_fails_when_both_sources_corrupt(fake_engine, fake_net, monkeypatch):
    calls, state = fake_net
    bases = ("https://fake-primary/", "https://fake-fallback/")
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", bases)
    mapping = _url_mapping(bases)
    evil = b"EVIL-BYTES-SAME-LEN!" + b"X" * (
        len(CONTENTS["model.pth"]) - len(b"EVIL-BYTES-SAME-LEN!")
    )
    mapping[bases[0] + "model.pth"] = evil
    mapping[bases[1] + "model.pth"] = evil
    state["mapping"] = mapping

    result = xe.download_engine()
    assert result["ok"] is False
    assert "model.pth" in result["error"]
    # битый файл не установлен в models/xtts_v2
    assert not os.path.exists(os.path.join(fake_engine, "model.pth"))


def test_download_engine_cancel_keeps_partial_for_resume(fake_engine, fake_net, monkeypatch):
    calls, state = fake_net
    bases = ("https://fake-only/",)
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", bases)
    state["mapping"] = _url_mapping(bases)

    cancel_flag = {"cancelled": False}
    reads = {"n": 0}
    monkeypatch.setattr(xe, "_CHUNK_SIZE", 4)  # файл 17 байт — качается несколькими чанками

    def on_read():
        reads["n"] += 1
        if reads["n"] == 2:  # отменяем после второй порции model.pth
            cancel_flag["cancelled"] = True

    state["on_read"] = on_read
    result = xe.download_engine(cancelled_cb=cancel_flag)
    assert result["cancelled"] is True
    parts = [n for n in os.listdir(fake_engine) if n.endswith(".part")]
    assert "model.pth.part" in parts, "частичная закачка должна сохраниться для докачки"
    partial_size = os.path.getsize(os.path.join(fake_engine, "model.pth.part"))
    assert 0 < partial_size < len(CONTENTS["model.pth"])

    # Второй запуск: докачка продолжается с сохранённого оффсета (Range)
    state["on_read"] = None
    cancel_flag["cancelled"] = False
    result2 = xe.download_engine(cancelled_cb=cancel_flag)
    assert result2["ok"] is True, result2
    assert any(offset > 0 for offset in state["offsets"]), "ожидалась докачка с Range"


# ── Diagnostics: движок не участвует в блокирующем восстановлении ───────────────


def test_get_broken_critical_ignores_engine():
    from engine.env_core.diagnostics import get_broken_critical

    results = {"xtts_engine": "engine missing: model.pth", "torch": "boom"}
    assert get_broken_critical(results) == ["torch"]

    # и движок сам по себе не считается поломкой для pre-GUI восстановления
    assert get_broken_critical({"xtts_engine": "engine missing: model.pth"}) == []


# ── i18n: ключи движка есть в обоих языках ─────────────────────────────────────


def test_engine_i18n_keys_present():
    from i18n import LANGUAGES

    keys = [
        "status_engine_missing",
        "engine_offer_title",
        "engine_offer_headline",
        "engine_offer_msg",
        "engine_offer_download",
        "engine_offer_later",
        "engine_dl_title",
        "engine_dl_overall",
        "engine_dl_done_msg",
        "engine_missing_hint",
    ]
    for lang in ("ru", "en"):
        for key in keys:
            assert key in LANGUAGES[lang], f"{lang}: {key}"


# ── Фоновая предзагрузка: при отсутствии движка — предложение, не падение ─────

try:
    import tkinter  # noqa: F401

    _TK_OK = True
except Exception:
    _TK_OK = False

try:
    import pygame  # noqa: F401

    _PYGAME_OK = True
except Exception:
    _PYGAME_OK = False


@pytest.mark.skipif(not (_TK_OK and _PYGAME_OK), reason="нужны tkinter и pygame")
def test_preload_offers_engine_download_when_missing(monkeypatch):
    import engine.gui.generation as gen

    monkeypatch.setattr("engine.xtts_engine.engine_ready", lambda: False)
    gen._engine_offer_active = False

    seen = {}
    monkeypatch.setattr(gen, "set_status", lambda s: seen.setdefault("status", s))
    monkeypatch.setattr(gen, "set_stage", lambda s: None)
    monkeypatch.setattr(gen, "_request_engine_offer", lambda: seen.setdefault("offer", True))

    def _boom():
        raise AssertionError("get_tts не должен вызываться без движка")

    import sys
    import types

    fake_tts_runner = types.ModuleType("engine.tts_runner")
    fake_tts_runner.get_tts = _boom
    monkeypatch.setitem(sys.modules, "engine.tts_runner", fake_tts_runner)

    gen._preload_model()
    assert seen.get("offer") is True
    assert seen.get("status")  # статус «движок отсутствует» показан
    assert gen.model_ready is False


@pytest.mark.skipif(not (_TK_OK and _PYGAME_OK), reason="нужны tkinter и pygame")
def test_preload_loads_model_when_engine_ready(monkeypatch):
    import sys
    import types

    import engine.gui.generation as gen

    monkeypatch.setattr("engine.xtts_engine.engine_ready", lambda: True)
    monkeypatch.setattr(gen, "set_status", lambda s: None)
    monkeypatch.setattr(gen, "set_stage", lambda s: None)

    fake_tts_runner = types.ModuleType("engine.tts_runner")
    fake_tts_runner.get_tts = lambda: object()
    monkeypatch.setitem(sys.modules, "engine.tts_runner", fake_tts_runner)

    gen._preload_model()
    assert gen.model_ready is True


def test_complete_partial_file_is_verified_and_promoted_without_network(
    fake_engine, fake_net, monkeypatch
):
    calls, state = fake_net
    bases = ("https://fake-only/",)
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", bases)
    state["mapping"] = _url_mapping(bases)
    with open(os.path.join(fake_engine, "model.pth.part"), "wb") as f:
        f.write(CONTENTS["model.pth"])
    result = xe.download_engine()
    assert result["ok"]
    assert not any(url.endswith("model.pth") for url, _ in calls)


def test_short_response_retries_from_partial(fake_engine, fake_net, monkeypatch):
    bases = ("https://fake-only/",)
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", bases)
    monkeypatch.setattr(xe, "_RETRY_BACKOFF_SEC", 0)
    offsets = []

    def open_url(url, offset=0, timeout=30):
        name = url.rsplit("/", 1)[-1]
        data = CONTENTS[name]
        offsets.append((name, offset))
        response = _FakeRawResponse(data, offset)
        if name == "model.pth" and offset == 0:
            original = response.read
            count = [0]

            def read(n):
                count[0] += 1
                return original(4) if count[0] == 1 else b""

            response.read = read
        return response

    monkeypatch.setattr(xe, "_open_url", open_url)
    assert xe.download_engine()["ok"]
    assert ("model.pth", 4) in offsets


def test_invalid_range_never_appends_to_partial(fake_engine, monkeypatch):
    entry = xe.ENGINE_FILES[0]
    partial = os.path.join(fake_engine, entry["name"] + ".part")
    with open(partial, "wb") as out:
        out.write(CONTENTS[entry["name"]][:4])
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", ("https://fake-only/",))

    def bad_response(url, offset=0, timeout=30):
        response = _FakeRawResponse(CONTENTS[entry["name"]], offset)
        response.headers["Content-Range"] = "bytes 5-10/17"
        return response

    monkeypatch.setattr(xe, "_open_url", bad_response)
    with pytest.raises(RuntimeError, match="Content-Range"):
        xe._download_one(entry, 0, None, None, 1, 1)
    assert open(partial, "rb").read() == CONTENTS[entry["name"]][:4]


def test_official_model_uses_lfs_sha256_not_coqui_version_marker(tmp_path):
    model_entry = next(entry for entry in xe.ENGINE_FILES if entry["name"] == "model.pth")
    marker_entry = next(entry for entry in xe.ENGINE_FILES if entry["name"] == "hash.md5")
    assert model_entry["size"] == 1867929118
    assert (
        model_entry["sha256"] == "c7ea20001c6a0a841c77e252d8409f6a74fb423e79b3206a0771ba5989776187"
    )
    assert "md5" not in model_entry
    assert marker_entry["md5_file"] == "10f92b55c512af7a8d39d650547a15a7"
    data = b"trusted synthetic weights; not the marker"
    assert hashlib.md5(data).hexdigest() != marker_entry["md5_file"]
    model = tmp_path / "model.pth"
    model.write_bytes(data)
    entry = {**model_entry, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    assert xe.verify_engine_file(str(model), entry) == (True, "ok")
    model.write_bytes(b"X" * len(data))
    valid, detail = xe.verify_engine_file(str(model), entry)
    assert not valid and "SHA-256" in detail


def test_marker_file_is_still_checked_independently(tmp_path):
    marker = tmp_path / "hash.md5"
    entry = next(entry for entry in xe.ENGINE_FILES if entry["name"] == "hash.md5")
    marker.write_text(xe.OFFICIAL_MODEL_MARKER, encoding="ascii")
    assert xe.verify_engine_file(str(marker), entry) == (True, "ok")
    marker.write_text("a" * 32, encoding="ascii")
    assert not xe.verify_engine_file(str(marker), entry)[0]


def test_generic_optional_file_md5_is_not_silently_ignored(tmp_path):
    file = tmp_path / "other"
    file.write_bytes(b"content")
    entry = {"name": "other", "size": len(b"content"), "md5": hashlib.md5(b"content").hexdigest()}
    assert xe.verify_engine_file(str(file), entry) == (True, "ok")
    entry["md5"] = "0" * 32
    assert "md5 не совпал" in xe.verify_engine_file(str(file), entry)[1]


def test_initial_event_includes_unverified_saved_part_before_network(
    fake_engine, fake_net, monkeypatch
):
    calls, state = fake_net
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", ("https://fake-only/",))
    state["mapping"] = _url_mapping(xe.ENGINE_BASE_URLS)
    (fake_engine / "model.pth.part").write_bytes(CONTENTS["model.pth"][:7])
    events = []
    assert xe.download_engine(progress_cb=events.append)["ok"]
    assert events[0]["stage"] == "saved" and events[0]["overall_done"] == 7
    assert any(e.get("stage") == "resume" and e["file_done"] == 7 for e in events)
    assert any(url.endswith("model.pth") and offset == 7 for url, offset in calls)


def test_range_ignored_by_primary_tries_range_on_fallback_first(fake_engine, monkeypatch):
    entry = xe.ENGINE_FILES[0]
    (fake_engine / "model.pth.part").write_bytes(CONTENTS["model.pth"][:7])
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", ("https://primary/", "https://fallback/"))
    calls = []

    def open_url(url, offset=0, timeout=30):
        calls.append((url, offset))
        return _FakeRawResponse(CONTENTS["model.pth"], 0 if "primary" in url else offset)

    monkeypatch.setattr(xe, "_open_url", open_url)
    assert xe._download_one(entry, 0, None, None, 1, 1) == len(CONTENTS["model.pth"])
    assert len(calls) == 2 and all(offset == 7 for _, offset in calls)
    assert (fake_engine / "model.pth").read_bytes() == CONTENTS["model.pth"]


def test_ignored_range_replays_prefix_without_losing_saved_bytes(fake_engine, monkeypatch):
    entry = xe.ENGINE_FILES[0]
    partial = fake_engine / "model.pth.part"
    partial.write_bytes(CONTENTS["model.pth"][:7])
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", ("https://only/",))
    monkeypatch.setattr(xe, "_CHUNK_SIZE", 3)
    monkeypatch.setattr(
        xe, "_open_url", lambda *args, **kwargs: _FakeRawResponse(CONTENTS["model.pth"])
    )
    events = []
    xe._download_one(entry, 0, events.append, None, 1, 1)
    assert any(e.get("stage") == "replay" and e.get("replay_done") == 7 for e in events)
    assert (fake_engine / "model.pth").read_bytes() == CONTENTS["model.pth"]


def test_ignored_range_mismatched_prefix_preserves_part(fake_engine, monkeypatch):
    entry = xe.ENGINE_FILES[0]
    partial = fake_engine / "model.pth.part"
    partial.write_bytes(b"WRONG!")
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", ("https://only/",))
    monkeypatch.setattr(
        xe, "_open_url", lambda *args, **kwargs: _FakeRawResponse(CONTENTS["model.pth"])
    )
    with pytest.raises(RuntimeError, match="отличается от источника"):
        xe._download_one(entry, 0, None, None, 1, 1)
    assert partial.read_bytes() == b"WRONG!"


def test_complete_hash_failure_is_quarantined_not_erased(fake_engine, monkeypatch):
    entry = xe.ENGINE_FILES[0]
    partial = fake_engine / "model.pth.part"
    bad = b"X" * entry["size"]
    partial.write_bytes(bad)
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", ("https://only/",))
    monkeypatch.setattr(
        xe,
        "_open_url",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            urllib.error.HTTPError("url", 404, "not found", {}, None)
        ),
    )
    with pytest.raises(RuntimeError, match="SHA-256"):
        xe._download_one(entry, 0, None, None, 1, 1)
    saved = list(fake_engine.glob("model.pth.part.invalid-*"))
    assert len(saved) == 1 and saved[0].read_bytes() == bad
    assert not (fake_engine / "model.pth").exists()


def test_incomplete_read_saves_partial_payload_for_range_resume(fake_engine, monkeypatch):
    import http.client

    entry = xe.ENGINE_FILES[0]
    monkeypatch.setattr(xe, "ENGINE_BASE_URLS", ("https://only/",))
    monkeypatch.setattr(xe, "_RETRY_BACKOFF_SEC", 0)
    calls = []

    def open_url(url, offset=0, timeout=30):
        calls.append(offset)
        response = _FakeRawResponse(CONTENTS["model.pth"], offset)
        if not offset:

            def fail_read(n):
                raise http.client.IncompleteRead(CONTENTS["model.pth"][:5], 10)

            response.read = fail_read
        return response

    monkeypatch.setattr(xe, "_open_url", open_url)
    xe._download_one(entry, 0, None, None, 1, 1)
    assert calls == [0, 5]
    assert (fake_engine / "model.pth").read_bytes() == CONTENTS["model.pth"]


def test_engine_download_lock_prevents_concurrent_writers(fake_engine, fake_net):
    from engine.install_lock import InstallLock

    lock = InstallLock(str(fake_engine / ".download.lock"))
    assert lock.acquire("another download")
    try:
        result = xe.download_engine()
        assert not result["ok"] and "уже выполняется" in result["error"]
        assert fake_net[0] == []
    finally:
        lock.release()


def test_hard_process_exit_preserves_progress_and_next_process_resumes(tmp_path):
    import subprocess
    import sys
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    data = bytes(range(256)) * 16384
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            header = self.headers.get("Range")
            requests.append(header)
            offset = int(header[6:-1]) if header else 0
            self.send_response(206 if header else 200)
            if header:
                self.send_header("Content-Range", f"bytes {offset}-{len(data) - 1}/{len(data)}")
            self.send_header("Content-Length", str(len(data) - offset))
            self.end_headers()
            try:
                self.wfile.write(data[offset:])
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    script = r"""
import os, sys
from engine import xtts_engine as xe
xe.ENGINE_DIR = sys.argv[1]
xe.ENGINE_FILES = ({"name": "model.pth", "size": int(sys.argv[3]), "sha256": sys.argv[4]},)
xe.ENGINE_TOTAL_BYTES = int(sys.argv[3])
xe.ENGINE_BASE_URLS = (sys.argv[2],)
xe._RETRY_BACKOFF_SEC = 0
xe._CHUNK_SIZE = 262144
def event(e):
    if sys.argv[5] == "kill" and e.get("file_done", 0) >= 524288:
        os._exit(45)
result = xe.download_engine(progress_cb=event)
assert result["ok"], result
"""
    args = [
        sys.executable,
        "-c",
        script,
        str(tmp_path),
        f"http://127.0.0.1:{server.server_port}/",
        str(len(data)),
        hashlib.sha256(data).hexdigest(),
    ]
    try:
        first = subprocess.run([*args, "kill"], capture_output=True, timeout=20)
        assert first.returncode == 45, first.stderr
        part = tmp_path / "model.pth.part"
        offset = part.stat().st_size
        assert 524288 <= offset < len(data)
        second = subprocess.run([*args, "finish"], capture_output=True, timeout=20)
        assert second.returncode == 0, second.stderr
        assert f"bytes={offset}-" in requests
        assert (tmp_path / "model.pth").read_bytes() == data
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
