from pathlib import Path
from functools import partial
from unittest.mock import MagicMock

import pytest

from engine.env_core import llama_setup as llama, rvc_setup as rvc, torch_setup


@pytest.fixture
def env(tmp_path, monkeypatch):
    site = tmp_path / "site-packages"
    site.mkdir()
    (site / "original.txt").write_text("old")
    monkeypatch.setattr(llama, "SITE_PACKAGES", str(site))
    monkeypatch.setattr(llama, "_check_llama_dependencies", lambda target: None)
    monkeypatch.setattr(rvc, "SITE_PACKAGES", str(site))
    monkeypatch.setattr(llama, "CHECKPOINT_PATH", str(tmp_path / "llama-checkpoint"))
    monkeypatch.setattr(llama, "INSTALLED_BACKEND_PATH", str(tmp_path / "llama-backend"))
    monkeypatch.setattr(torch_setup, "torch_status", lambda *args: {"installed": False})
    return site


def simulate_builder(site, fail=False):
    def build(progress, *args):
        stage = Path(args[-1] if len(args) == 1 else args[-2])
        assert stage != site
        assert (site / "original.txt").read_text() == "old"
        (stage / "original.txt").write_text("modified")
        (stage / "candidate.txt").write_text("new")
        if fail:
            raise RuntimeError("simulated pip error")
        return {"installed": True, "backend": "cpu"}

    return build


@pytest.mark.parametrize("kind", ["rvc", "llama"])
def test_install_failure_keeps_original(env, monkeypatch, kind):
    if kind == "rvc":
        monkeypatch.setattr(rvc, "_install_rvc", simulate_builder(env, fail=True))
        call = rvc.install_rvc
    else:
        monkeypatch.setattr(llama, "_install_llama_cpp", simulate_builder(env, fail=True))
        call = partial(llama.install_llama_cpp, backend="cpu")
    with pytest.raises(RuntimeError, match="simulated pip"):
        call()
    assert (env / "original.txt").read_text() == "old"
    assert not (env / "candidate.txt").exists()
    assert not (env.parent / ".xtts-torch-transaction.json").exists()


@pytest.mark.parametrize("kind", ["rvc", "llama"])
def test_failure_after_promotion_rolls_back(env, monkeypatch, kind):
    checks = []

    def status(target):
        checks.append(Path(target))
        return {"installed": len(checks) == 1, "path": str(target), "error": "post-swap failure"}

    if kind == "rvc":
        monkeypatch.setattr(rvc, "_install_rvc", simulate_builder(env))
        monkeypatch.setattr(rvc, "rvc_status", status)
        call = rvc.install_rvc
    else:
        monkeypatch.setattr(llama, "_install_llama_cpp", simulate_builder(env))
        monkeypatch.setattr(llama, "llama_cpp_status", status)
        monkeypatch.setattr(
            llama, "smoke_test_gpu_init", lambda *a, **kw: {"ok": True, "skipped": False}
        )
        call = partial(llama.install_llama_cpp, backend="cpu")
    with pytest.raises(RuntimeError, match="проверку"):
        call()
    assert len(checks) == 2 and checks[-1] == env
    assert (env / "original.txt").read_text() == "old"
    assert not (env / "candidate.txt").exists()


@pytest.mark.parametrize("kind", ["rvc", "llama"])
def test_success_promotes_verified_copy(env, monkeypatch, kind):
    seen = []

    def status(target):
        seen.append(Path(target))
        return {"installed": True, "path": str(target)}

    if kind == "rvc":
        monkeypatch.setattr(rvc, "_install_rvc", simulate_builder(env))
        monkeypatch.setattr(rvc, "rvc_status", status)
        result = rvc.install_rvc()
    else:
        monkeypatch.setattr(llama, "_install_llama_cpp", simulate_builder(env))
        monkeypatch.setattr(llama, "llama_cpp_status", status)
        monkeypatch.setattr(
            llama, "smoke_test_gpu_init", lambda *a, **kw: {"ok": True, "skipped": False}
        )
        result = llama.install_llama_cpp(backend="cpu")
        assert llama.get_installed_backend() == "cpu"
    assert result["installed"]
    assert seen[0] != env and seen[1] == env
    assert (env / "original.txt").read_text() == "modified"
    assert (env / "candidate.txt").exists()


@pytest.mark.parametrize("kind", ["rvc", "llama"])
def test_existing_torch_regression_aborts_install(env, monkeypatch, kind):
    before = {"installed": True, "version": "2.2.2", "cuda_kernel_ok": True}
    after = {"installed": True, "version": "2.2.2", "cuda_kernel_ok": False}
    monkeypatch.setattr(
        torch_setup, "torch_status", lambda target=None: before if target is None else after
    )
    if kind == "rvc":
        monkeypatch.setattr(rvc, "_install_rvc", simulate_builder(env))
        monkeypatch.setattr(rvc, "rvc_status", lambda target: {"installed": True})
        call = rvc.install_rvc
    else:
        monkeypatch.setattr(llama, "_install_llama_cpp", simulate_builder(env))
        monkeypatch.setattr(llama, "llama_cpp_status", lambda target: {"installed": True})
        call = partial(llama.install_llama_cpp, backend="cpu")
    with pytest.raises(RuntimeError, match="CUDA"):
        call()
    assert (env / "original.txt").read_text() == "old"


def test_uninstall_rvc_keeps_shared_dependencies(env):
    for name in ("rvc_python", "fairseq", "hydra", "hydra_core-1.0.dist-info", "av", "omegaconf"):
        (env / name).mkdir()
    (env / "rvc_python-0.1.dist-info").mkdir()
    assert rvc.uninstall_rvc()
    assert not (env / "rvc_python").exists()
    assert not (env / "rvc_python-0.1.dist-info").exists()
    for name in ("fairseq", "hydra", "hydra_core-1.0.dist-info", "av", "omegaconf"):
        assert (env / name).exists()


def test_uninstall_llama_keeps_shared_directories(env):
    for name in ("llama_cpp", "llama_cpp_python-0.1.dist-info", "bin", "include", "lib"):
        (env / name).mkdir()
    (env / "lib" / "llama_shared").write_text("keep")
    assert llama.uninstall_llama_cpp()
    assert not (env / "llama_cpp").exists()
    for name in ("bin", "include", "lib"):
        assert (env / name).exists()
    assert (env / "lib" / "llama_shared").exists()


def test_llama_gpu_failure_does_not_install_cpu(env, tmp_path, monkeypatch):
    monkeypatch.setattr(llama, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(llama, "PORTABLE_TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(llama, "PORTABLE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(llama, "detect_cpu", lambda: {"name": "CPU"})
    monkeypatch.setattr(
        llama, "detect_gpu", lambda: {"vendor": "nvidia", "cuda_version": "12.1", "name": "GPU"}
    )
    calls = []
    monkeypatch.setattr("engine.env_core.diagnostics.get_python_env_info", lambda: {})
    monkeypatch.setattr("engine.env_core.diagnostics.format_env_info", lambda info: "environment")
    monkeypatch.setattr(
        llama.subprocess, "Popen", lambda cmd, **kw: (calls.append(cmd) or MagicMock(returncode=1))
    )
    monkeypatch.setattr("engine.env_core.diagnostics._read_pip_output", lambda *args: None)
    with pytest.raises(RuntimeError, match="CPU не устанавливается"):
        llama._install_llama_cpp(backend="cuda", site_packages=str(env))
    assert len(calls) == 1


def test_rvc_probe_real_import_from_target_and_no_host_fallback(env, tmp_path, monkeypatch):
    target = tmp_path / "quoted' target"
    pkg = target / "rvc_python"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "infer.py").write_text("class RVCInference: pass\n")
    assert rvc.rvc_status(str(target))["installed"]
    other = tmp_path / "empty"
    other.mkdir()
    monkeypatch.setenv("PYTHONPATH", str(target))
    assert not rvc.rvc_status(str(other))["installed"]


def test_llama_probe_real_import_from_target_and_integrity(env, tmp_path):
    target = tmp_path / "quoted' target"
    pkg = target / "llama_cpp"
    pkg.mkdir(parents=True)
    for name in llama._REQUIRED_PACKAGE_FILES:
        (pkg / name).write_text("")
    assert llama.llama_cpp_status(str(target))["installed"]
    (pkg / "llama.py").unlink()
    assert not llama.llama_cpp_status(str(target))["installed"]


def test_python_env_info_works_without_nonexistent_llama_helper(monkeypatch, tmp_path):
    from engine.env_core import diagnostics

    monkeypatch.setattr(diagnostics, "SITE_PACKAGES", str(tmp_path))
    monkeypatch.setattr(
        diagnostics.subprocess,
        "run",
        lambda *a, **kw: MagicMock(returncode=0, stdout="ok", stderr=""),
    )
    info = diagnostics.get_python_env_info()
    assert info["site_packages"] == [str(tmp_path)]
    assert info["target"] == str(tmp_path)


def test_rvc_internal_pip_commands_target_only_staging(env, tmp_path, monkeypatch):
    from engine.env_core import diagnostics

    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setattr(rvc, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(rvc, "PORTABLE_TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(rvc, "PORTABLE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(
        rvc,
        "_download_verified_wheel",
        lambda url, name, expected, cache, progress_cb=None: str(tmp_path / name),
    )
    monkeypatch.setattr(
        diagnostics,
        "parse_requirements_txt",
        lambda: {"numpy": "numpy==1.26.4", "pyyaml": "PyYAML==6.0.2"},
    )
    monkeypatch.setattr(diagnostics, "_read_pip_output", lambda *a: None)
    monkeypatch.setattr(
        rvc, "detect_torch_build", lambda site: ("cpu", "https://example.invalid/cpu")
    )
    monkeypatch.setattr(rvc, "rvc_status", lambda site: {"installed": True})
    commands = []

    def popen(cmd, **kwargs):
        commands.append(cmd)
        assert cmd[cmd.index("--target") + 1] == str(stage)
        assert kwargs["env"]["PYTHONPATH"].split(__import__("os").pathsep)[0] == str(stage)
        if any(str(item).endswith(rvc._RVC_WHEEL) for item in cmd):
            metadata = stage / "rvc_python-1.0.dist-info"
            metadata.mkdir()
            (metadata / "METADATA").write_text(
                "Name: rvc-python\nVersion: 1.0\nRequires-Dist: made-up-dependency>=1\n"
            )
        return MagicMock(returncode=0)

    def capture(cmd, env, progress_cb=None):
        commands.append(cmd)
        assert cmd[cmd.index("--target") + 1] == str(stage)
        return 0, "ok"

    monkeypatch.setattr(rvc.subprocess, "Popen", popen)
    monkeypatch.setattr(rvc, "_run_pip_capture", capture)
    assert rvc._install_rvc(site_packages=str(stage))["installed"]
    assert any("numpy==1.26.4" in cmd and "--upgrade" in cmd for cmd in commands)
    assert any("PyYAML==6.0.2" in cmd and "--upgrade" in cmd for cmd in commands)
    assert (env / "original.txt").read_text() == "old"


def test_llama_gpu_smoke_uses_args_not_interpolation(env, tmp_path, monkeypatch):
    model = tmp_path / "model' file.gguf"
    model.write_text("stub")
    target = tmp_path / "site' path"

    def fake_run(cmd, **kw):
        assert cmd[-2:] == [str(target), str(model)]
        assert str(model) not in cmd[2]
        assert str(target) not in cmd[2]
        return MagicMock(returncode=0, stdout="SMOKE_OK", stderr="")

    monkeypatch.setattr(llama.subprocess, "run", fake_run)
    assert llama.smoke_test_gpu_init("cuda", str(model), site_packages=str(target))["ok"]


def test_llama_cancel_after_promotion_rolls_back(env, monkeypatch):
    state = {"cancelled": False}
    monkeypatch.setattr(llama, "_install_llama_cpp", simulate_builder(env))

    def status(target):
        if Path(target) == env:
            state["cancelled"] = True
        return {"installed": True, "path": str(target)}

    monkeypatch.setattr(llama, "llama_cpp_status", status)
    monkeypatch.setattr(
        llama, "smoke_test_gpu_init", lambda *a, **kw: {"ok": True, "skipped": False}
    )
    with pytest.raises(RuntimeError, match="отменена"):
        llama.install_llama_cpp(backend="cpu", cancel_cb=lambda: state["cancelled"])
    assert (env / "original.txt").read_text() == "old"
    assert not (env / "candidate.txt").exists()
    assert not (env.parent / "llama-backend").exists()


def test_llama_cancel_before_copy_does_not_start_pip(env, monkeypatch):
    monkeypatch.setattr(llama, "_install_llama_cpp", lambda *args: pytest.fail("unexpected pip"))
    with pytest.raises(RuntimeError, match="отменена"):
        llama.install_llama_cpp(backend="cpu", cancel_cb=lambda: True)
    assert (env / "original.txt").read_text() == "old"


def test_gpu_llama_rejects_cpu_only_build_even_without_model(env, monkeypatch):
    monkeypatch.setattr(
        llama,
        "_install_llama_cpp",
        lambda progress, resume, backend, model, stage, cancel: {
            "installed": True,
            "backend": "cuda",
        },
    )
    monkeypatch.setattr(
        llama, "llama_cpp_status", lambda target: {"installed": True, "gpu_offload": False}
    )
    monkeypatch.setattr(
        llama,
        "smoke_test_gpu_init",
        lambda *a, **kw: pytest.fail("must check backend before smoke"),
    )
    with pytest.raises(RuntimeError, match="GPU-offload"):
        llama.install_llama_cpp(backend="cuda")
    assert (env / "original.txt").read_text() == "old"


def test_llama_probe_reports_actual_offload_result(tmp_path):
    target = tmp_path / "site"
    pkg = target / "llama_cpp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("def llama_supports_gpu_offload(): return False\n")
    (pkg / "llama.py").write_text("")
    (pkg / "llama_cache.py").write_text("")
    status = llama.llama_cpp_status(str(target))
    assert status["installed"] and status["gpu_offload"] is False
    (pkg / "__init__.py").write_text("def llama_supports_gpu_offload(): return True\n")
    # Remove cached bytecode because timestamp/size may be identical.
    import shutil

    shutil.rmtree(pkg / "__pycache__", ignore_errors=True)
    assert llama.llama_cpp_status(str(target))["gpu_offload"] is True


def test_uninstall_torch_preserves_unrelated_packages(env, monkeypatch, tmp_path):
    monkeypatch.setattr(torch_setup, "SITE_PACKAGES", str(env))
    monkeypatch.setattr(torch_setup, "TORCH_INSTALLED_VARIANT_PATH", str(tmp_path / "variant"))
    monkeypatch.setattr(torch_setup, "TORCH_CHECKPOINT_PATH", str(tmp_path / "checkpoint"))
    for name in (
        "torch",
        "torch-2.2.2.dist-info",
        "torchaudio",
        "torchvision",
        "torchcrepe",
        "nvidia",
        "nvidia_cuda_runtime-1.dist-info",
        "triton",
    ):
        (env / name).mkdir()
    assert torch_setup.uninstall_torch()
    for name in ("torch", "torch-2.2.2.dist-info", "torchaudio", "torchvision"):
        assert not (env / name).exists()
    for name in ("torchcrepe", "nvidia", "nvidia_cuda_runtime-1.dist-info", "triton"):
        assert (env / name).exists()


def test_llama_cancel_waits_for_real_subprocess_before_rollback(env, tmp_path, monkeypatch):
    import subprocess
    import sys
    import threading

    monkeypatch.setattr(llama, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(llama, "PORTABLE_TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(llama, "PORTABLE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(llama, "detect_cpu", lambda: {"name": "CPU"})
    monkeypatch.setattr(
        llama, "detect_gpu", lambda: {"vendor": "nvidia", "cuda_version": "12.1", "name": "GPU"}
    )
    monkeypatch.setattr("engine.env_core.diagnostics.get_python_env_info", lambda: {})
    monkeypatch.setattr("engine.env_core.diagnostics.format_env_info", lambda info: "environment")
    real_popen = subprocess.Popen
    child = []

    def fake_popen(cmd, **kwargs):
        proc = real_popen(
            [
                sys.executable,
                "-u",
                "-c",
                "import time; print('working', flush=True); time.sleep(1)",
            ],
            **kwargs,
        )
        child.append(proc)
        return proc

    monkeypatch.setattr(llama.subprocess, "Popen", fake_popen)
    cancelled = threading.Event()
    timer = threading.Timer(0.5, cancelled.set)
    timer.start()
    try:
        with pytest.raises(RuntimeError, match="отменена"):
            llama._install_llama_cpp(
                backend="cuda", site_packages=str(env), cancel_cb=cancelled.is_set
            )
        assert child and child[0].returncode == 0
    finally:
        timer.cancel()
        for proc in child:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


@pytest.mark.parametrize(
    "gpu, expected",
    [
        ({"cuda_version": "12.8", "compute_capability": (8, 6)}, "cu124"),
        ({"cuda_version": "12.8", "compute_capability": (12, 0)}, ""),
        ({"cuda_version": "13.0", "compute_capability": (12, 0)}, "cu130"),
        ({"cuda_version": "13.0", "compute_capability": (6, 1)}, "cu124"),
        ({"cuda_version": "12.2", "compute_capability": (5, 2)}, ""),
        ({"cuda_version": "unknown"}, ""),
    ],
)
def test_llama_cuda_indices_do_not_assume_driver_version_is_wheel_version(gpu, expected):
    assert llama._select_cuda_index(gpu) == expected


def test_nvidia_without_compatible_driver_never_silently_chooses_cpu():
    backend, url = llama._pick_llama_backend(
        {"vendor": "nvidia", "cuda_version": "12.8", "compute_capability": (12, 0)}
    )
    assert backend == "cuda" and url == ""


def test_uninstall_rolls_back_when_deletion_fails(env, monkeypatch):
    (env / "rvc_python").mkdir()
    (env / "rvc_python" / "keep").write_text("working")

    def broken_remove(path):
        if Path(path).name == "rvc_python":
            raise PermissionError("locked")
        return original(path)

    original = rvc.shutil.rmtree
    monkeypatch.setattr(rvc.shutil, "rmtree", broken_remove)
    with pytest.raises(PermissionError):
        rvc.uninstall_rvc()
    assert (env / "rvc_python" / "keep").read_text() == "working"


def test_rvc_windows_fairseq_dependency_repair_stays_in_copy(env, tmp_path, monkeypatch):
    import os
    from engine.env_core import diagnostics

    stage = tmp_path / "candidate"
    stage.mkdir()
    monkeypatch.setattr(rvc, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(rvc, "PORTABLE_TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(rvc, "PORTABLE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(
        rvc,
        "_download_verified_wheel",
        lambda url, name, expected, cache, progress_cb=None: str(tmp_path / name),
    )
    monkeypatch.setattr(rvc.sys, "platform", "win32")
    monkeypatch.setattr(
        diagnostics,
        "parse_requirements_txt",
        lambda: {
            "numpy": "numpy==1.26.4",
            "pyyaml": "PyYAML==6.0.3",
            "portalocker": "portalocker==3.2.0",
        },
    )
    monkeypatch.setattr(diagnostics, "_read_pip_output", lambda *a: None)
    monkeypatch.setattr(
        rvc, "detect_torch_build", lambda site: ("cpu", "https://example.invalid/cpu")
    )
    states = iter(
        [{"installed": False, "error": "No module named 'portalocker'"}, {"installed": True}]
    )
    monkeypatch.setattr(rvc, "rvc_status", lambda site: next(states))
    cmds = []

    def popen(cmd, **kw):
        cmds.append(cmd)
        assert cmd[cmd.index("--target") + 1] == str(stage)
        assert kw["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(stage)
        if any("fairseq-0.12" in str(item) for item in cmd):
            dist = stage / "fairseq-0.12.dist-info"
            dist.mkdir()
            (dist / "METADATA").write_text(
                "Name: fairseq\nVersion: 0.12\nRequires-Dist: sacrebleu\nRequires-Dist: dataclasses\nRequires-Dist: random-helper>=1\n"
            )
        if any(str(item).endswith(rvc._RVC_WHEEL) for item in cmd):
            dist = stage / "rvc_python-1.0.dist-info"
            dist.mkdir()
            (dist / "METADATA").write_text(
                "Name: rvc-python\nVersion: 1.0\nRequires-Dist: fairseq==0.12.2\n"
            )
        return MagicMock(returncode=0)

    def capture(cmd, env, progress_cb=None):
        cmds.append(cmd)
        assert cmd[cmd.index("--target") + 1] == str(stage)
        if any("fairseq-0.12" in str(item) for item in cmd):
            dist = stage / "fairseq-0.12.dist-info"
            dist.mkdir(exist_ok=True)
            (dist / "METADATA").write_text(
                "Name: fairseq\nVersion: 0.12\nRequires-Dist: sacrebleu\nRequires-Dist: dataclasses\nRequires-Dist: random-helper>=1\n"
            )
        if "sacrebleu" in cmd:
            dist = stage / "sacrebleu-1.dist-info"
            dist.mkdir(exist_ok=True)
            (dist / "METADATA").write_text(
                "Name: sacrebleu\nRequires-Dist: random-small-helper>=1\n"
            )
        return 0, "ok"

    monkeypatch.setattr(rvc.subprocess, "Popen", popen)
    monkeypatch.setattr(rvc, "_run_pip_capture", capture)
    assert rvc._install_rvc(site_packages=str(stage))["installed"]
    assert any("sacrebleu" in cmd for cmd in cmds)
    assert any("portalocker==3.2.0" in cmd and "--no-deps" in cmd for cmd in cmds)
    assert not any("dataclasses" in cmd for cmd in cmds)
    assert (env / "original.txt").read_text() == "old"


def test_unknown_missing_rvc_module_is_not_installed_automatically(env, tmp_path, monkeypatch):
    from engine.env_core import diagnostics

    stage = tmp_path / "candidate"
    stage.mkdir()
    monkeypatch.setattr(rvc, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(rvc, "PORTABLE_TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(rvc, "PORTABLE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(
        rvc,
        "_download_verified_wheel",
        lambda url, name, expected, cache, progress_cb=None: str(tmp_path / name),
    )
    monkeypatch.setattr(diagnostics, "parse_requirements_txt", lambda: {})
    monkeypatch.setattr(diagnostics, "_read_pip_output", lambda *a: None)
    monkeypatch.setattr(
        rvc,
        "rvc_status",
        lambda site: {"installed": False, "error": "No module named 'untrusted_module'"},
    )
    calls = []

    def popen(cmd, **kw):
        calls.append(cmd)
        if any(str(item).endswith(rvc._RVC_WHEEL) for item in cmd):
            dist = stage / "rvc_python-1.dist-info"
            dist.mkdir()
            (dist / "METADATA").write_text("Name: rvc-python\nVersion: 1\n")
        return MagicMock(returncode=0)

    monkeypatch.setattr(rvc.subprocess, "Popen", popen)
    monkeypatch.setattr(
        rvc, "_run_pip_capture", lambda cmd, env, progress_cb=None: (calls.append(cmd) or (0, ""))
    )
    with pytest.raises(RuntimeError, match="импорт не удался"):
        rvc._install_rvc(site_packages=str(stage))
    assert not any("untrusted_module" in cmd for cmd in calls)


def test_cleanup_keeps_unrelated_packages_with_similar_names(tmp_path):
    from engine.env_core import llama_setup as llama, rvc_setup as rvc

    own = [
        "llama_cpp",
        "llama_cpp_python-0.3.1.dist-info",
        "rvc_python",
        "rvc_python-0.1.0.dist-info",
    ]
    unrelated = [
        "llama_cpp_server",
        "llama_cpp_agent-1.0.dist-info",
        "llama_cpp_python_tools-1.0.dist-info",
        "rvc_python_extra",
        "rvc_python_tools-1.0.dist-info",
    ]
    for name in own + unrelated:
        (tmp_path / name).mkdir()
    llama._clean_previous_install(str(tmp_path))
    rvc._uninstall_rvc(site_packages=str(tmp_path))
    assert all(not (tmp_path / name).exists() for name in own)
    assert all((tmp_path / name).exists() for name in unrelated)


def test_rvc_baseline_version_change_rolls_back(env, monkeypatch):
    from engine.env_core import diagnostics

    monkeypatch.setattr(
        diagnostics, "parse_requirements_txt", lambda: {"example-pkg": "example-pkg==1.0"}
    )
    old = env / "example_pkg-1.0.dist-info"
    old.mkdir()
    (old / "METADATA").write_text("Name: example-pkg\nVersion: 1.0\n")

    def build(progress, stage):
        import shutil

        shutil.rmtree(Path(stage) / old.name)
        new = Path(stage) / "example_pkg-2.0.dist-info"
        new.mkdir()
        (new / "METADATA").write_text("Name: example-pkg\nVersion: 2.0\n")
        return {"installed": True}

    monkeypatch.setattr(rvc, "_install_rvc", build)
    monkeypatch.setattr(rvc, "rvc_status", lambda target: {"installed": True})
    with pytest.raises(RuntimeError, match="example-pkg"):
        rvc.install_rvc()
    assert (old / "METADATA").exists()
    assert not (env / "example_pkg-2.0.dist-info").exists()


def _test_dist(target, name, version, requirements=()):
    directory = target / f"{name.replace('-', '_')}-{version}.dist-info"
    directory.mkdir()
    (directory / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        + "".join(f"Requires-Dist: {req}\n" for req in requirements),
        encoding="utf-8",
    )


def test_llama_dependency_metadata_checked_only_in_target(tmp_path):
    _test_dist(
        tmp_path,
        "llama-cpp-python",
        "0.3.1",
        ["numpy>=1.20", "diskcache>=5.6.1", 'server-package; extra == "server"'],
    )
    _test_dist(tmp_path, "numpy", "1.26.4")
    with pytest.raises(RuntimeError, match="diskcache.*отсутствует"):
        llama._check_llama_dependencies(str(tmp_path))
    _test_dist(tmp_path, "diskcache", "5.6.0")
    with pytest.raises(RuntimeError, match="несовместимая версия"):
        llama._check_llama_dependencies(str(tmp_path))
    import shutil

    shutil.rmtree(tmp_path / "diskcache-5.6.0.dist-info")
    _test_dist(tmp_path, "diskcache", "5.6.3")
    llama._check_llama_dependencies(str(tmp_path))
    _test_dist(tmp_path, "diskcache", "5.6.4")
    with pytest.raises(RuntimeError, match="несколько версий"):
        llama._check_llama_dependencies(str(tmp_path))


def test_llama_rejects_missing_dependency_and_keeps_live_environment(tmp_path, monkeypatch):
    site = tmp_path / "site-packages"
    site.mkdir()
    (site / "original.txt").write_text("safe")
    monkeypatch.setattr(llama, "SITE_PACKAGES", str(site))
    monkeypatch.setattr(torch_setup, "torch_status", lambda *args: {"installed": False})

    def build(progress, resume, backend, model, stage, cancel):
        _test_dist(Path(stage), "llama-cpp-python", "0.3.1", ["diskcache>=5.6.1"])
        return {"installed": True, "backend": "cpu"}

    monkeypatch.setattr(llama, "_install_llama_cpp", build)
    monkeypatch.setattr(llama, "llama_cpp_status", lambda target: {"installed": True})
    with pytest.raises(RuntimeError, match="diskcache"):
        llama.install_llama_cpp(backend="cpu")
    assert (site / "original.txt").read_text() == "safe"
    assert list(site.iterdir()) == [site / "original.txt"]


def test_llama_probe_cannot_use_dependency_from_pythonpath(tmp_path, monkeypatch):
    target = tmp_path / "target"
    host = tmp_path / "host"
    pkg = target / "llama_cpp"
    pkg.mkdir(parents=True)
    host.mkdir()
    (host / "test_fake_llama_dep.py").write_text("value = 1\n")
    (pkg / "__init__.py").write_text("import test_fake_llama_dep\n")
    for name in ("llama.py", "llama_cache.py"):
        (pkg / name).touch()
    monkeypatch.setenv("PYTHONPATH", str(host))
    assert not llama.llama_cpp_status(str(target))["installed"]
    (target / "test_fake_llama_dep.py").write_text("value = 1\n")
    assert llama.llama_cpp_status(str(target))["installed"]


@pytest.mark.parametrize(
    "requirements, error",
    [
        ([], "не указаны зависимости"),
        (["foo[bar]>=1"], "extras"),
        (["foo @ https://example.com/foo.whl"], "URL"),
        (["invalid requirement !!!"], "invalid requirement"),
    ],
)
def test_llama_rejects_unverifiable_dependencies(tmp_path, requirements, error):
    _test_dist(tmp_path, "llama-cpp-python", "0.3.1", requirements)
    with pytest.raises(RuntimeError, match=error):
        llama._check_llama_dependencies(str(tmp_path))


def test_cancel_waits_for_build_child_before_discarding_stage(env, tmp_path, monkeypatch):
    import subprocess
    import sys
    import threading

    monkeypatch.setattr(llama, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(llama, "PORTABLE_TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(llama, "PORTABLE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(llama, "detect_cpu", lambda: {"name": "CPU"})
    monkeypatch.setattr(
        llama, "detect_gpu", lambda: {"vendor": "nvidia", "cuda_version": "12.1", "name": "GPU"}
    )
    monkeypatch.setattr("engine.env_core.diagnostics.get_python_env_info", lambda: {})
    monkeypatch.setattr("engine.env_core.diagnostics.format_env_info", lambda info: "environment")
    real_popen = subprocess.Popen
    process = []
    messages = []
    marker = tmp_path / "child_finished"

    def fake_popen(cmd, **kwargs):
        stage = Path(cmd[cmd.index("--target") + 1])
        child_code = (
            "import pathlib,time; time.sleep(1); "
            f"pathlib.Path({str(stage / 'built')!r}).write_text('done'); "
            f"pathlib.Path({str(marker)!r}).write_text('done')"
        )
        parent_code = (
            "import subprocess,sys; "
            f"subprocess.run([sys.executable, '-c', {child_code!r}], check=True)"
        )
        proc = real_popen([sys.executable, "-c", parent_code], **kwargs)
        process.append(proc)
        return proc

    monkeypatch.setattr(llama.subprocess, "Popen", fake_popen)
    cancelled = threading.Event()
    timer = threading.Timer(0.3, cancelled.set)
    timer.start()
    try:
        with pytest.raises(RuntimeError, match="отменена"):
            llama.install_llama_cpp(
                backend="cuda", cancel_cb=cancelled.is_set, progress_cb=messages.append
            )
        assert marker.read_text() == "done"
        assert process[0].returncode == 0
        assert not (env / "built").exists()
        assert (env / "original.txt").read_text() == "old"
        assert any("ожидаю завершения pip" in line for line in messages)
        assert not (env.parent / ".xtts-torch-transaction.json").exists()
    finally:
        timer.cancel()
        for proc in process:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


def test_rvc_baseline_rechecks_metadata_when_directory_mtime_is_unchanged(tmp_path):
    import os
    import shutil

    _test_dist(tmp_path, "demo-package", "1.0")
    pins = {"demo-package": "demo-package==1.0"}
    before = rvc._baseline_versions(str(tmp_path), pins)
    timestamp = tmp_path.stat()
    shutil.rmtree(tmp_path / "demo_package-1.0.dist-info")
    _test_dist(tmp_path, "demo-package", "2.0")
    os.utime(tmp_path, ns=(timestamp.st_atime_ns, timestamp.st_mtime_ns))
    after = rvc._baseline_versions(str(tmp_path), pins)
    assert before == {"demo-package": ("1.0",)}
    assert after == {"demo-package": ("2.0",)}


def test_llama_missing_dependencies_only_in_staged_copy(tmp_path, monkeypatch):
    from engine import first_run
    from engine.env_core import diagnostics

    _test_dist(tmp_path, "numpy", "1.26.4")
    _test_dist(tmp_path, "jinja2", "3.1.6")
    _test_dist(tmp_path, "markupsafe", "3.0.3")
    pins = {
        "numpy": "numpy==1.26.4",
        "jinja2": "Jinja2==3.1.6",
        "markupsafe": "MarkupSafe==3.0.3",
        "typing_extensions": "typing_extensions==4.15.0",
    }
    monkeypatch.setattr(diagnostics, "parse_requirements_txt", lambda: pins)
    calls = []
    monkeypatch.setattr(first_run, "_run_pip", lambda args, cb: calls.append(args))
    llama._ensure_llama_runtime_dependencies(str(tmp_path))
    assert len(calls) == 1
    assert calls[0][calls[0].index("--target") + 1] == str(tmp_path)
    assert "diskcache==5.6.3" in calls[0] and "typing_extensions==4.15.0" in calls[0]
    assert "numpy==1.26.4" not in calls[0]
    assert "--no-deps" in calls[0] and "--only-binary=:all:" in calls[0]


def test_llama_dependency_cancel_does_not_invoke_pip(tmp_path, monkeypatch):
    from engine import first_run

    monkeypatch.setattr(first_run, "_run_pip", lambda *args: pytest.fail("no pip"))
    with pytest.raises(RuntimeError, match="отменена"):
        llama._ensure_llama_runtime_dependencies(str(tmp_path), cancel_cb=lambda: True)
