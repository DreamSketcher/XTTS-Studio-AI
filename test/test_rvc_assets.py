import os
import hashlib
import types
from pathlib import Path

import pytest

from engine import rvc_assets
from engine.install_lock import InstallLock
from engine.resumable_download import DownloadControl
from engine.rvc_pipeline import _create_verified_rvc_engine


@pytest.fixture
def assets(tmp_path, monkeypatch):
    data = {"one.pt": b"original weights", "two.onnx": b"another asset"}
    files = tuple(
        (name, len(body), hashlib.sha256(body).hexdigest()) for name, body in data.items()
    )
    monkeypatch.setattr(rvc_assets, "FILES", files)
    monkeypatch.setattr(rvc_assets, "TOTAL", sum(len(v) for v in data.values()))
    monkeypatch.setattr(
        "engine.install_lock.INSTALL_LOCK", InstallLock(tmp_path / "environment.lock")
    )
    return data


def test_prepare_validates_and_reuses_existing_files(assets, tmp_path, monkeypatch):
    import io

    calls = []

    def open_url(request, timeout):
        calls.append(request.full_url)
        response = io.BytesIO(assets[request.full_url.rsplit("/", 1)[-1]])
        response.status = 200
        response.headers = {}
        return response

    monkeypatch.setattr("urllib.request.urlopen", open_url)
    events = []
    rvc_assets.prepare_assets(tmp_path, progress_cb=events.append)
    assert rvc_assets.missing_files(tmp_path) == []
    rvc_assets.require_assets(tmp_path)
    assert len(calls) == 2
    rvc_assets.prepare_assets(tmp_path)
    assert len(calls) == 2
    assert any(e["stage"] == "download" for e in events)
    assert events[-1]["overall_done"] == rvc_assets.TOTAL
    (tmp_path / "base_model" / "one.pt").write_bytes(b"x" * len(assets["one.pt"]))
    assert rvc_assets.missing_files(tmp_path) == ["one.pt"]
    with pytest.raises(RuntimeError, match="повреждены"):
        rvc_assets.require_assets(tmp_path)


def test_bad_download_never_replaces_existing_file(assets, tmp_path, monkeypatch):
    import io

    target = tmp_path / "base_model"
    target.mkdir()
    (target / "one.pt").write_bytes(b"existing")

    def bad(request, timeout):
        response = io.BytesIO(b"x" * len(assets["one.pt"]))
        response.status = 200
        response.headers = {}
        return response

    monkeypatch.setattr("urllib.request.urlopen", bad)
    with pytest.raises(RuntimeError, match="SHA-256"):
        rvc_assets.prepare_assets(tmp_path)
    assert (target / "one.pt").read_bytes() == b"existing"
    saved = list(target.glob("one.pt.part.invalid-*"))
    assert len(saved) == 1
    assert saved[0].read_bytes() == b"x" * len(assets["one.pt"])
    assert not (target / "one.pt.part").exists()


def test_cancel_before_download_keeps_existing_data(assets, tmp_path):
    control = DownloadControl()
    control.cancel()
    with pytest.raises(InterruptedError):
        rvc_assets.prepare_assets(tmp_path, control)
    assert not list((tmp_path / "base_model").glob("*.part"))


def test_library_downloader_is_replaced_and_restored_even_on_failure(assets, tmp_path, monkeypatch):
    monkeypatch.setattr(rvc_assets, "package_dir", lambda: tmp_path)

    def upstream(_):
        pytest.fail("unverified download attempted")

    module = types.SimpleNamespace(download_rvc_models=upstream)
    module.RVCInference = lambda device: module.download_rvc_models(str(tmp_path))
    with pytest.raises(RuntimeError, match="отсутствуют"):
        _create_verified_rvc_engine(module, "cpu:0")
    assert module.download_rvc_models is upstream
    folder = tmp_path / "base_model"
    folder.mkdir()
    for name, data in assets.items():
        (folder / name).write_bytes(data)
    _create_verified_rvc_engine(module, "cpu:0")
    assert module.download_rvc_models is upstream
    module.RVCInference = lambda device: module.download_rvc_models(str(tmp_path / "other"))
    with pytest.raises(RuntimeError, match="каталог|Каталог"):
        _create_verified_rvc_engine(module, "cpu:0")
    assert module.download_rvc_models is upstream


def test_library_without_guard_hook_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(rvc_assets, "package_dir", lambda: tmp_path)
    with pytest.raises(RuntimeError, match="Несовместимая"):
        _create_verified_rvc_engine(types.SimpleNamespace(), "cpu:0")


def test_isolated_can_reuse_verified_shared_assets_without_copy(assets, tmp_path, monkeypatch):
    from engine import rvc_environment

    shared = tmp_path / "shared" / "base_model"
    shared.mkdir(parents=True)
    for name, data in assets.items():
        (shared / name).write_bytes(data)
    isolated = tmp_path / "isolated-assets"
    monkeypatch.setattr(rvc_assets, "shared_package_dir", lambda: shared.parent)
    monkeypatch.setattr(rvc_environment, "mode", lambda: "isolated")
    monkeypatch.setattr(rvc_environment, "is_worker", lambda: False)
    rvc_assets.reuse_shared_assets(isolated)
    for name, data in assets.items():
        target = isolated / "base_model" / name
        assert target.read_bytes() == data
        assert os.path.samefile(target, shared / name)
    assert rvc_assets.missing_files(isolated) == []


def test_isolated_never_links_unverified_or_overwrites_existing_assets(
    assets, tmp_path, monkeypatch
):
    from engine import rvc_environment

    shared = tmp_path / "shared" / "base_model"
    shared.mkdir(parents=True)
    (shared / "one.pt").write_bytes(b"wrong")
    (shared / "two.onnx").write_bytes(assets["two.onnx"])
    target = tmp_path / "isolated" / "base_model"
    target.mkdir(parents=True)
    (target / "two.onnx").write_bytes(b"existing")
    monkeypatch.setattr(rvc_assets, "shared_package_dir", lambda: shared.parent)
    monkeypatch.setattr(rvc_environment, "mode", lambda: "isolated")
    monkeypatch.setattr(rvc_environment, "is_worker", lambda: False)
    rvc_assets.reuse_shared_assets(target.parent)
    assert not (target / "one.pt").exists()
    assert (target / "two.onnx").read_bytes() == b"existing"
    assert (shared / "one.pt").read_bytes() == b"wrong"


def test_require_assets_reports_each_hash_and_rejects_corrupt(assets, tmp_path, monkeypatch):
    from engine import rvc_assets

    folder = tmp_path / "base_model"
    folder.mkdir()
    for name, data in assets.items():
        (folder / name).write_bytes(data)
    events = []
    rvc_assets.require_assets(tmp_path, progress_cb=events.append)
    assert [e["stage"] for e in events] == ["verify", "verified", "verify", "verified"]
    assert all(event["valid"] for event in events if event["stage"] == "verified")
    (folder / "one.pt").write_bytes(b"invalid")
    events.clear()
    with pytest.raises(RuntimeError, match="one.pt"):
        rvc_assets.require_assets(tmp_path, progress_cb=events.append)
    assert any(e.get("file") == "one.pt" and e.get("valid") is False for e in events)


def test_shared_reuses_verified_isolated_assets_without_download(assets, tmp_path, monkeypatch):
    from engine import rvc_environment

    isolated = tmp_path / "isolated"
    src = isolated / "base_model"
    src.mkdir(parents=True)
    for name, data in assets.items():
        (src / name).write_bytes(data)
    target = tmp_path / "shared"
    monkeypatch.setattr(rvc_environment, "RVC_ASSETS", isolated)
    monkeypatch.setattr(rvc_environment, "mode", lambda: "shared")
    monkeypatch.setattr(rvc_environment, "is_worker", lambda: False)
    events = []
    rvc_assets.reuse_shared_assets(target, progress_cb=events.append)
    assert rvc_assets.missing_files(target) == []
    assert all(os.path.samefile(src / name, target / "base_model" / name) for name in assets)
    assert len([event for event in events if event["stage"] == "reused"]) == 2


def test_shared_reuse_never_overwrites_or_copies_on_link_error(assets, tmp_path, monkeypatch):
    from engine import rvc_environment

    isolated = tmp_path / "isolated"
    src = isolated / "base_model"
    src.mkdir(parents=True)
    for name, data in assets.items():
        (src / name).write_bytes(data)
    target = tmp_path / "shared" / "base_model"
    target.mkdir(parents=True)
    (target / "one.pt").write_bytes(b"existing")
    monkeypatch.setattr(rvc_environment, "RVC_ASSETS", isolated)
    monkeypatch.setattr(rvc_environment, "mode", lambda: "shared")
    monkeypatch.setattr(rvc_environment, "is_worker", lambda: False)
    monkeypatch.setattr(os, "link", lambda *a: (_ for _ in ()).throw(OSError("no hardlinks")))
    events = []
    rvc_assets.reuse_shared_assets(target.parent, progress_cb=events.append)
    assert (target / "one.pt").read_bytes() == b"existing"
    assert not (target / "two.onnx").exists()
    assert any(
        event["stage"] == "reuse_failed" and "no hardlinks" in event["error"] for event in events
    )


def test_require_assets_traces_full_path_and_missing_reason(assets, tmp_path):
    events = []
    with pytest.raises(RuntimeError):
        rvc_assets.require_assets(tmp_path, progress_cb=events.append)
    event = events[0]
    assert event["path"] == str(tmp_path / "base_model" / "one.pt")
    assert "FileNotFoundError" in event["stat_error"]
    assert event["size"] is None
