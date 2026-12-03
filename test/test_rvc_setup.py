import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import engine.env_core.rvc_setup as rvc


@pytest.fixture
def tmp_env(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    site = base / "site"
    site.mkdir()
    temp_dir = base / "temp"
    cache_dir = base / "pip_cache"

    monkeypatch.setattr(rvc, "BASE_DIR", str(base))
    monkeypatch.setattr(rvc, "SITE_PACKAGES", str(site))
    monkeypatch.setattr(rvc, "PORTABLE_TEMP_DIR", str(temp_dir))
    monkeypatch.setattr(rvc, "PORTABLE_CACHE_DIR", str(cache_dir))

    yield {"base": base, "site": site}


class TestBuildConstraints:
    def test_build_with_installed(self, tmp_env, monkeypatch):
        for name, version in (("torch", "2.11.0+cu128"), ("numpy", "1.26.4")):
            dist = tmp_env["site"] / f"{name}-{version}.dist-info"
            dist.mkdir()
            (dist / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n")

        frozen = {
            "torch": "torch==2.11.0",
            "numpy": "numpy==1.26.4",
            "unknown_pkg": "unknown_pkg==1.0.0",
        }
        lines = rvc._build_rvc_constraints(frozen, tmp_env["site"])
        assert any("torch==2.11.0+cu128" in l for l in lines)
        assert any("numpy==1.26.4" in l for l in lines)
        # unknown остается как в requirements
        assert any("unknown_pkg==1.0.0" in l for l in lines)


class TestDetectTorchVariant:
    def test_from_metadata(self, tmp_env, monkeypatch):
        dist = tmp_env["site"] / "torch-2.11.0.dist-info"
        dist.mkdir()
        metadata = dist / "METADATA"
        metadata.write_text("Name: torch\nVersion: 2.11.0+cu128\n")
        assert rvc._detect_installed_torch_variant(tmp_env["site"]) == "cu128"
        metadata.write_text("Name: torch\nVersion: 2.2.2+cu121\n")
        assert rvc._detect_installed_torch_variant(tmp_env["site"]) == "cu121"
        metadata.write_text("Name: torch\nVersion: 2.2.2+cpu\n")
        assert rvc._detect_installed_torch_variant(tmp_env["site"]) == "cpu"

    def test_not_installed(self, tmp_env, monkeypatch):
        monkeypatch.setattr(
            "importlib.metadata.version", lambda x: (_ for _ in ()).throw(Exception())
        )
        assert rvc._detect_installed_torch_variant(tmp_env["site"]) is None


class TestFallbackCuda:
    def test_nvidia_smi_ok(self, monkeypatch):
        def fake_run(*a, **kw):
            return MagicMock(returncode=0)

        monkeypatch.setattr(rvc.subprocess, "run", fake_run)
        assert rvc._fallback_cuda_available() is True

    def test_no_cuda(self, monkeypatch):
        def fake_run(*a, **kw):
            raise FileNotFoundError()

        monkeypatch.setattr(rvc.subprocess, "run", fake_run)
        assert rvc._fallback_cuda_available() is False


class TestDetectTorchBuild:
    def test_installed(self, tmp_env, monkeypatch):
        monkeypatch.setattr(rvc, "_detect_installed_torch_variant", lambda sp: "cu128")
        variant, url = rvc.detect_torch_build(tmp_env["site"])
        assert variant == "cu128"
        assert "cu128" in url

    def test_not_installed_fallback_cpu(self, tmp_env, monkeypatch):
        monkeypatch.setattr(rvc, "_detect_installed_torch_variant", lambda sp: None)
        # мок _pick_torch_variant
        monkeypatch.setattr(
            "engine.env_core.torch_setup._pick_torch_variant",
            lambda gpu: ("cpu", "https://download.pytorch.org/whl/cpu"),
        )
        monkeypatch.setattr("engine.env_core.cpu_gpu.detect_gpu", lambda: {"vendor": "unknown"})

        variant, url = rvc.detect_torch_build(tmp_env["site"])
        assert variant == "cpu"


class TestReadRequiresDist:
    def test_read(self, tmp_env):
        site = Path(tmp_env["site"])
        dist_info = site / "somepackage-1.0.dist-info"
        dist_info.mkdir()
        (dist_info / "METADATA").write_text(
            'Name: somepackage\nRequires-Dist: numpy>=1.0\nRequires-Dist: torch==2.11.0; extra == "dev"\nRequires-Dist: librosa\n',
            encoding="utf-8",
        )

        deps = rvc._read_requires_dist("somepackage")
        assert "numpy>=1.0" in deps
        assert "librosa" in deps
        # extra == dev должен быть пропущен
        assert not any("extra ==" in d for d in deps)

    def test_no_dist(self, tmp_env):
        assert rvc._read_requires_dist("nonexistent") == []


class TestRunPipCapture:
    def test_capture(self, tmp_env, monkeypatch):
        # мок Popen и _read_pip_output
        mock_proc = MagicMock()
        mock_proc.wait.return_value = 0
        mock_proc.returncode = 0

        def fake_popen(*a, **kw):
            return mock_proc

        monkeypatch.setattr(rvc.subprocess, "Popen", fake_popen)
        monkeypatch.setattr(
            "engine.env_core.diagnostics._read_pip_output",
            lambda proc, cb: cb("line1") if cb else None,
        )

        rc, output = rvc._run_pip_capture(["pip", "install"], {}, progress_cb=lambda x: None)
        assert rc == 0
        assert "line1" in output


class TestInstallWithRetry:
    def test_retry_on_permission_error(self, tmp_env, monkeypatch):
        calls = {"count": 0}

        def fake_capture(cmd, env, progress_cb=None):
            calls["count"] += 1
            if calls["count"] == 1:
                return 1, "PermissionError: WinError 5"
            return 0, "ok"

        monkeypatch.setattr(rvc, "_run_pip_capture", fake_capture)

        rc, out = rvc._install_with_retry(["pip", "install", "--upgrade", "pkg"], {})
        assert rc == 0
        assert calls["count"] == 2

    def test_no_retry_on_other_error(self, tmp_env, monkeypatch):
        monkeypatch.setattr(rvc, "_run_pip_capture", lambda *a, **kw: (1, "other error"))

        rc, out = rvc._install_with_retry(["pip", "install", "pkg"], {})
        assert rc == 1


class TestRvcStatus:
    def test_installed(self, monkeypatch):
        def fake_run(*a, **kw):
            return MagicMock(returncode=0, stdout="RVC_OK", stderr="")

        monkeypatch.setattr(rvc.subprocess, "run", fake_run)

        status = rvc.rvc_status()
        assert status["installed"] is True

    def test_not_installed(self, monkeypatch):
        def fake_run(*a, **kw):
            return MagicMock(returncode=1, stdout="RVC_FAIL=No module", stderr="")

        monkeypatch.setattr(rvc.subprocess, "run", fake_run)

        status = rvc.rvc_status()
        assert status["installed"] is False


def test_windows_fairseq_wheel_is_verified_and_reused(tmp_path, monkeypatch):
    import hashlib
    import io

    content = b"verified wheel bytes"
    name = "fairseq-0.12.3.1-cp311-cp311-win_amd64.whl"
    monkeypatch.setitem(rvc._FAIRSEQ_WHEELS, "3.11", (name, hashlib.sha256(content).hexdigest()))
    calls = []

    def download(request, timeout):
        calls.append(request.full_url)
        return io.BytesIO(content)

    monkeypatch.setattr(rvc.urllib.request, "urlopen", download)
    path = Path(rvc._download_fairseq_wheel("3.11", str(tmp_path)))
    assert path.read_bytes() == content
    assert calls == [rvc._FAIRSEQ_RELEASE + name]
    assert rvc._download_fairseq_wheel("3.11", str(tmp_path)) == str(path)
    assert len(calls) == 1


def test_bad_or_unsupported_fairseq_wheel_never_reaches_install(tmp_path, monkeypatch):
    import io

    monkeypatch.setitem(rvc._FAIRSEQ_WHEELS, "3.11", ("fairseq.whl", "0" * 64))
    monkeypatch.setattr(rvc.urllib.request, "urlopen", lambda *args, **kwargs: io.BytesIO(b"wrong"))
    with pytest.raises(RuntimeError, match="SHA-256"):
        rvc._download_fairseq_wheel("3.11", str(tmp_path))
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(RuntimeError, match="нет проверенной|Нет проверенной"):
        rvc._download_fairseq_wheel("3.13", str(tmp_path))


def test_rvc_wheel_download_is_pinned_to_expected_bytes(tmp_path, monkeypatch):
    import hashlib
    import io

    data = b"rvc-wheel"
    monkeypatch.setattr(rvc.urllib.request, "urlopen", lambda *args, **kwargs: io.BytesIO(data))
    wheel = rvc._download_verified_wheel(
        rvc._RVC_WHEEL_URL, rvc._RVC_WHEEL, hashlib.sha256(data).hexdigest(), str(tmp_path)
    )
    assert Path(wheel).read_bytes() == data
    Path(wheel).write_bytes(b"wrong")
    with pytest.raises(RuntimeError, match="SHA-256"):
        rvc._download_verified_wheel(rvc._RVC_WHEEL_URL, rvc._RVC_WHEEL, "0" * 64, str(tmp_path))
    assert Path(wheel).read_bytes() == b"wrong"


def test_uninstall_and_reinstall_preserve_rvc_weights_and_partial_data(tmp_path):
    package = tmp_path / "rvc_python"
    base = package / "base_model"
    base.mkdir(parents=True)
    (base / "hubert_base.pt").write_bytes(b"weights")
    (base / "rmvpe.pt.part").write_bytes(b"incomplete")
    (package / "infer.py").write_text("code")
    rvc._uninstall_rvc(site_packages=str(tmp_path))
    assert not package.exists()
    backup = tmp_path / rvc._RVC_ASSET_BACKUP
    assert (backup / "hubert_base.pt").read_bytes() == b"weights"
    assert (backup / "rmvpe.pt.part").read_bytes() == b"incomplete"
    package.mkdir()
    rvc._restore_rvc_assets(str(tmp_path))
    assert (base / "rmvpe.pt.part").read_bytes() == b"incomplete"
    assert not backup.exists()


def test_rvc_asset_backup_conflicts_fail_without_removing_either_copy(tmp_path):
    base = tmp_path / "rvc_python" / "base_model"
    base.mkdir(parents=True)
    (base / "x").write_bytes(b"original")
    backup = tmp_path / rvc._RVC_ASSET_BACKUP
    backup.mkdir()
    (backup / "x").write_bytes(b"saved")
    with pytest.raises(RuntimeError, match="Две копии"):
        rvc._uninstall_rvc(site_packages=str(tmp_path))
    with pytest.raises(RuntimeError, match="путь занят"):
        rvc._restore_rvc_assets(str(tmp_path))
    assert (base / "x").read_bytes() == b"original"
    assert (backup / "x").read_bytes() == b"saved"
