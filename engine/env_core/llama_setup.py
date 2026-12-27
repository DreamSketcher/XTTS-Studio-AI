# -*- coding: utf-8 -*-
"""
engine/env_core/llama_setup.py — логика установки и проверки llama-cpp-python.
"""

import os
import re
import sys
import json
import subprocess
import threading
import time
import shutil
from typing import Optional
from engine.env_core.cpu_gpu import detect_cpu, detect_gpu

# Вычисляем корень проекта динамически
_CORE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(_CORE_DIR))

PYTHON_EXE = sys.executable
SITE_PACKAGES = os.path.join(PROJECT_ROOT, "python", "xtts_env", "Lib", "site-packages")
PORTABLE_TEMP_DIR = os.path.join(PROJECT_ROOT, "python", "temp")
PORTABLE_CACHE_DIR = os.path.join(PROJECT_ROOT, "python", "pip_cache")

_REQUIRED_PACKAGE_FILES = ("__init__.py", "llama.py", "llama_cache.py")

CHECKPOINT_PATH = os.path.join(PROJECT_ROOT, ".llama_install_checkpoint.json")
INSTALLED_BACKEND_PATH = os.path.join(PROJECT_ROOT, ".llama_installed_backend.json")
BROKEN_BACKENDS_PATH = os.path.join(PROJECT_ROOT, ".llama_broken_backends.json")


def mark_backend_broken(backend: str):
    broken = get_broken_backends()
    broken.add(backend)
    try:
        with open(BROKEN_BACKENDS_PATH, "w", encoding="utf-8") as f:
            json.dump(sorted(broken), f)
    except Exception:
        pass


def get_broken_backends() -> set:
    try:
        with open(BROKEN_BACKENDS_PATH, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def _save_installed_backend(backend: str):
    try:
        with open(INSTALLED_BACKEND_PATH, "w", encoding="utf-8") as f:
            json.dump({"backend": backend, "timestamp": time.time()}, f)
    except Exception:
        pass


def _clear_installed_backend():
    try:
        if os.path.exists(INSTALLED_BACKEND_PATH):
            os.remove(INSTALLED_BACKEND_PATH)
    except Exception:
        pass


def get_installed_backend() -> Optional[str]:
    try:
        with open(INSTALLED_BACKEND_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("backend")
    except Exception:
        return None


def _load_checkpoint() -> dict:
    try:
        with open(CHECKPOINT_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_checkpoint(stage: str, meta: dict = None):
    data = {"stage": stage, "timestamp": time.time(), "meta": meta or {}}
    try:
        with open(CHECKPOINT_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _clear_checkpoint():
    try:
        if os.path.exists(CHECKPOINT_PATH):
            os.remove(CHECKPOINT_PATH)
    except Exception:
        pass


def check_package_integrity(site_packages=None) -> dict:
    target = os.path.join(site_packages or SITE_PACKAGES, "llama_cpp")
    if not os.path.isdir(target):
        return {"present": False, "complete": False, "missing": list(_REQUIRED_PACKAGE_FILES)}
    missing = [f for f in _REQUIRED_PACKAGE_FILES if not os.path.isfile(os.path.join(target, f))]
    return {"present": True, "complete": not missing, "missing": missing}


def llama_cpp_status(site_packages=None) -> dict:
    target = site_packages or SITE_PACKAGES
    integrity = check_package_integrity(target)
    if not integrity["complete"]:
        return {
            "installed": False,
            "path": None,
            "error": "пакет отсутствует или неполон: " + ", ".join(integrity["missing"]),
        }
    probe = """import os, sys
sys.path.insert(0, sys.argv[1])
import llama_cpp
path = os.path.realpath(llama_cpp.__file__)
if os.path.commonpath([os.path.realpath(sys.argv[1]), path]) != os.path.realpath(sys.argv[1]):
    raise RuntimeError('llama_cpp импортирован вне целевого окружения')
print('OK=' + path)
try:
    print('GPU_OFFLOAD=' + str(bool(llama_cpp.llama_supports_gpu_offload())))
except Exception as exc:
    print('GPU_OFFLOAD_ERROR=' + str(exc))
"""
    try:
        proc = subprocess.run(
            [PYTHON_EXE, "-I", "-S", "-c", probe, target],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode == 0:
            lines = (proc.stdout or "").splitlines()
            path = next((line[3:] for line in lines if line.startswith("OK=")), None)
            if path:
                return {
                    "installed": True,
                    "path": path,
                    "error": None,
                    "gpu_offload": "GPU_OFFLOAD=True" in lines,
                    "gpu_offload_error": next(
                        (
                            line.split("=", 1)[1]
                            for line in lines
                            if line.startswith("GPU_OFFLOAD_ERROR=")
                        ),
                        None,
                    ),
                }
        return {
            "installed": False,
            "path": None,
            "error": (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip(),
        }
    except subprocess.TimeoutExpired:
        return {"installed": False, "path": None, "error": "проверка не уложилась в таймаут"}
    except Exception as exc:
        return {"installed": False, "path": None, "error": str(exc)}


def _cuda_index_from_version(cuda_version: str) -> str:
    if not cuda_version:
        return ""
    try:
        parts = cuda_version.strip().split(".")
        major = parts[0]
        minor = parts[1] if len(parts) > 1 else "0"
        return f"cu{major}{minor}"
    except Exception:
        return ""


def _select_cuda_index(gpu_info: dict) -> str:
    """Conservative documented wheel indices, not the driver's exact CUDA label."""
    try:
        parts = str(gpu_info.get("cuda_version") or "").split(".")
        reported = (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
    except ValueError:
        return ""
    capability = gpu_info.get("compute_capability")
    capability = tuple(capability) if capability else None
    # CUDA 12.4 predates Blackwell; require a documented CUDA 13 wheel for it.
    for version in ((13, 2), (13, 0), (12, 4), (12, 3), (12, 2), (12, 1), (11, 8)):
        if version > reported:
            continue
        if capability:
            if capability >= (10, 0) and version < (13, 0):
                continue
            if version >= (13, 0) and capability < (7, 5):
                continue
            if version < (13, 0) and capability < (6, 0):
                continue
        return _cuda_index_from_version(f"{version[0]}.{version[1]}")
    return ""


def _pick_llama_backend(gpu_info: dict) -> tuple:
    gpu = gpu_info or {}
    vendor = gpu.get("vendor", "unknown")
    if vendor == "nvidia":
        index = _select_cuda_index(gpu)
        return "cuda", f"https://abetlen.github.io/llama-cpp-python/whl/{index}" if index else ""
    if vendor in ("amd", "intel"):
        return "vulkan", "https://abetlen.github.io/llama-cpp-python/whl/vulkan"
    return "cpu", ""


def _build_install_cmd(backend: str, extra_index: str, site_packages: str) -> list:
    cmd = [
        PYTHON_EXE,
        "-m",
        "pip",
        "install",
        "llama-cpp-python",
        "--no-deps",
        "--target",
        site_packages,
        "--upgrade",
    ]
    if backend in ("cuda", "vulkan"):
        cmd.extend(["--index-url", extra_index, "--only-binary=:all:"])
    elif backend == "cpu":
        cmd.append("-v")
    return cmd


def _find_any_local_model() -> Optional[str]:
    models_dir = os.path.join(PROJECT_ROOT, "models")
    if not os.path.isdir(models_dir):
        return None
    for name in sorted(os.listdir(models_dir)):
        if name.lower().endswith(".gguf"):
            return os.path.join(models_dir, name)
    return None


def smoke_test_gpu_init(
    backend: str, model_path: str = None, timeout: float = 60.0, site_packages=None
) -> dict:
    if backend == "cpu":
        return {"ok": True, "skipped": False, "error": None}

    if not model_path:
        model_path = _find_any_local_model()
    elif not os.path.isfile(model_path):
        model_path = None

    if not model_path:
        return {"ok": True, "skipped": True, "error": None}

    probe = """import os, sys
sys.path.insert(0, sys.argv[1])
import llama_cpp
if os.path.commonpath([os.path.realpath(sys.argv[1]), os.path.realpath(llama_cpp.__file__)]) != os.path.realpath(sys.argv[1]):
    raise RuntimeError('llama_cpp импортирован вне целевого окружения')
m = llama_cpp.Llama(model_path=sys.argv[2], n_ctx=16, n_gpu_layers=-1, verbose=False)
print('SMOKE_OK')
"""

    try:
        proc = subprocess.run(
            [PYTHON_EXE, "-I", "-S", "-c", probe, site_packages or SITE_PACKAGES, model_path],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode == 0 and "SMOKE_OK" in out:
            return {"ok": True, "skipped": False, "error": None}
        if proc.returncode < 0:
            return {
                "ok": False,
                "skipped": False,
                "error": f"процесс завершён аварийно (код {proc.returncode})",
            }
        return {
            "ok": False,
            "skipped": False,
            "error": out.strip()[-500:] or f"exit code {proc.returncode}",
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "skipped": False, "error": "smoke-тест не уложился в таймаут"}
    except Exception as e:
        return {"ok": False, "skipped": False, "error": str(e)}


def resolve_backend() -> dict:
    cpu = detect_cpu()
    gpu = detect_gpu()
    backend, extra_index = _pick_llama_backend(gpu)
    return {
        "cpu": cpu,
        "gpu": gpu,
        "backend": backend,
        "extra_index": extra_index,
        "can_gpu": backend in ("cuda", "vulkan") and bool(extra_index),
        "install_command": _build_install_cmd(backend, extra_index, SITE_PACKAGES),
    }


def cleanup_orphaned_checkpoint():
    if not os.path.exists(CHECKPOINT_PATH):
        return
    checkpoint = _load_checkpoint()
    if checkpoint.get("stage") in (None, "", "done"):
        return
    try:
        if llama_cpp_status()["installed"]:
            _clear_checkpoint()
    except Exception:
        pass


def build_cmake_args(cpu: dict) -> str:
    flags = []
    if not cpu.get("avx2"):
        flags.append("-DGGML_AVX2=OFF")
    if not cpu.get("fma"):
        flags.append("-DGGML_FMA=OFF")
    if not cpu.get("f16c"):
        flags.append("-DGGML_F16C=OFF")
    if not cpu.get("avx"):
        flags.append("-DGGML_AVX=OFF")
    return " ".join(flags)


def _llama_entries(site_packages):
    if not os.path.isdir(site_packages):
        return []
    return [
        name
        for name in os.listdir(site_packages)
        if name.lower() == "llama_cpp"
        or re.fullmatch(
            r"llama[-_]cpp[-_]python[-_][0-9][a-z0-9_.+!-]*\.(?:dist|egg)-info",
            name,
            re.IGNORECASE,
        )
    ]


def _clean_previous_install(site_packages=None):
    """Remove only the exact module and distribution, not similarly named packages."""
    target = site_packages or SITE_PACKAGES
    for name in _llama_entries(target):
        full = os.path.join(target, name)
        if os.path.isdir(full):
            shutil.rmtree(full)
        else:
            os.remove(full)


def get_startup_install_state() -> dict:
    checkpoint = _load_checkpoint()
    stage = checkpoint.get("stage")

    if not stage or stage in ("", "done"):
        return {"state": "clean"}

    status = llama_cpp_status()
    if status["installed"]:
        return {"state": "installed", "path": status["path"]}

    age = None
    ts = checkpoint.get("timestamp")
    if ts:
        age = max(0.0, time.time() - ts)

    from engine.env_core.diagnostics import get_install_activity_status

    activity = get_install_activity_status()
    return {
        "state": "interrupted",
        "stage": stage,
        "age_seconds": age,
        "target_dir_files": activity["target_dir_files"],
        "meta": checkpoint.get("meta", {}),
    }


def _check_llama_dependencies(site_packages):
    """Require direct runtime dependencies from target metadata, not the host."""
    from engine.env_core._metadata import target_distributions
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    from packaging.version import Version

    installed = {}
    for dist in target_distributions(site_packages):
        name = dist.metadata.get("Name")
        if name:
            installed.setdefault(canonicalize_name(name), []).append(dist)
    llama = installed.get("llama-cpp-python", [])
    if len(llama) != 1:
        raise RuntimeError("Ожидалась одна запись METADATA llama-cpp-python в целевом окружении")
    requirements = llama[0].requires
    if not requirements:
        raise RuntimeError("В METADATA llama-cpp-python не указаны зависимости")
    for text in requirements:
        try:
            req = Requirement(text)
            if req.marker and not req.marker.evaluate({"extra": ""}):
                continue
            if req.url or req.extras:
                raise ValueError("URL или extras не поддерживаются")
            found = installed.get(canonicalize_name(req.name), [])
            if len(found) != 1:
                raise ValueError("пакет отсутствует или установлено несколько версий")
            if not req.specifier.contains(Version(found[0].version), prereleases=True):
                raise ValueError(f"несовместимая версия {found[0].version}")
        except Exception as exc:
            raise RuntimeError(f"Зависимость llama.cpp {text}: {exc}") from exc


def _ensure_llama_runtime_dependencies(stage, progress_cb=None, cancel_cb=None):
    """Install missing known direct dependencies only after explicit consent."""
    from engine.env_core._metadata import target_distributions
    from engine.env_core.diagnostics import parse_requirements_txt
    from engine.first_run import _run_pip

    installed = set()
    for dist in target_distributions(stage):
        name = dist.metadata.get("Name")
        if name:
            installed.add(re.sub(r"[-_.]+", "-", name).lower())
    pins = parse_requirements_txt()
    allowed = {
        "numpy": pins.get("numpy"),
        "jinja2": pins.get("jinja2"),
        "markupsafe": pins.get("markupsafe"),
        "typing-extensions": pins.get("typing_extensions") or pins.get("typing-extensions"),
        # Optional llama.cpp only. Cache data must never come from untrusted writers.
        "diskcache": "diskcache==5.6.3",
    }
    missing = []
    for name, pin in allowed.items():
        if name not in installed:
            if not pin or not re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.+!-]+", pin):
                raise RuntimeError(f"Не найдена безопасная фиксация зависимости {name}")
            missing.append(pin)
    if missing:
        if cancel_cb and cancel_cb():
            raise RuntimeError("Установка отменена")
        if progress_cb:
            progress_cb("Устанавливаю отсутствующие зависимости llama.cpp: " + ", ".join(missing))
        _run_pip(
            [
                "install",
                "--no-deps",
                "--only-binary=:all:",
                "--index-url",
                "https://pypi.org/simple",
                "--target",
                stage,
                *missing,
            ],
            progress_cb,
        )
        if cancel_cb and cancel_cb():
            raise RuntimeError("Установка отменена")


def install_llama_cpp(
    progress_cb=None,
    resume: bool = False,
    backend: str = None,
    model_path: str = None,
    *,
    _lock_held=False,
    cancel_cb=None,
    allow_optional_dependencies=False,
) -> dict:
    from engine.install_lock import installation
    from engine.staged_install import staged_install
    from engine.env_core.torch_setup import torch_status
    from engine.install_transaction import EnvironmentTransaction

    with installation("llama", already_held=_lock_held):
        EnvironmentTransaction(SITE_PACKAGES).recover()
        before = torch_status()

        def verify(target, result):
            _check_llama_dependencies(target)
            status = llama_cpp_status(target)
            if not status.get("installed"):
                raise RuntimeError(f"llama_cpp не прошёл проверку: {status.get('error')}")
            if result["backend"] in ("cuda", "vulkan") and not status.get("gpu_offload"):
                raise RuntimeError(
                    "llama.cpp не подтвердил доступность GPU-offload; проверьте сборку и драйвер"
                )
            if before.get("installed"):
                after = torch_status(target)
                fields = ("version", "torchaudio_version", "torchvision_version", "cuda_runtime")
                if not after.get("installed") or any(before.get(k) != after.get(k) for k in fields):
                    raise RuntimeError("Установка llama.cpp изменила или повредила рабочий PyTorch")
                if before.get("cuda_kernel_ok") and not after.get("cuda_kernel_ok"):
                    raise RuntimeError("После установки llama.cpp проверка CUDA больше не проходит")
            smoke = smoke_test_gpu_init(
                result["backend"], model_path=model_path, site_packages=target
            )
            if not smoke.get("ok"):
                raise RuntimeError(f"Проверка GPU llama.cpp не прошла: {smoke.get('error')}")
            result["gpu_smoke_skipped"] = smoke.get("skipped", False)
            result["path"] = status.get("path")

        def build(stage):
            if allow_optional_dependencies:
                _ensure_llama_runtime_dependencies(stage, progress_cb, cancel_cb)
            return _install_llama_cpp(progress_cb, resume, backend, model_path, stage, cancel_cb)

        result = staged_install(
            SITE_PACKAGES,
            build,
            verify,
            progress_cb,
            cancel_cb,
        )
        _clear_checkpoint()
        _save_installed_backend(result["backend"])
        if result.get("gpu_smoke_skipped") and progress_cb:
            progress_cb("⚠️ Нет GGUF-модели: GPU-инициализация не проверена.")
        return result


def _install_llama_cpp(
    progress_cb=None,
    resume: bool = False,
    backend: str = None,
    model_path: str = None,
    site_packages=None,
    cancel_cb=None,
) -> dict:
    from engine.env_core.diagnostics import (
        _read_pip_output,
        _install_watchdog,
    )

    site_packages = site_packages or SITE_PACKAGES

    def emit(line):
        if progress_cb:
            progress_cb(line)

    checkpoint = _load_checkpoint()
    is_resume = resume and checkpoint.get("stage") not in (None, "", "done")

    cpu = detect_cpu()
    gpu = detect_gpu()

    if is_resume:
        backend = checkpoint.get("meta", {}).get("backend") or backend or "cpu"
    if backend is None:
        backend, extra_index = _pick_llama_backend(gpu)
    elif backend == "cuda":
        if gpu.get("vendor") != "nvidia":
            raise RuntimeError("CUDA backend требует NVIDIA GPU и драйвер")
        index = _select_cuda_index(gpu)
        extra_index = f"https://abetlen.github.io/llama-cpp-python/whl/{index}" if index else ""
    elif backend == "vulkan":
        extra_index = "https://abetlen.github.io/llama-cpp-python/whl/vulkan"
    elif backend == "cpu":
        extra_index = ""
    else:
        raise RuntimeError(f"Неизвестный backend llama.cpp: {backend}")
    if backend in ("cuda", "vulkan") and not extra_index:
        raise RuntimeError(
            "Для этого GPU и версии драйвера не найден совместимый индекс llama.cpp; CPU автоматически не устанавливается"
        )

    emit(f"CPU: {cpu['name']}")
    if gpu.get("vendor") != "unknown":
        emit(
            f"GPU: {gpu.get('vendor', 'unknown').upper()} {gpu.get('name', '')} (VRAM: {gpu.get('vram_gb') or '?'} GB)"
        )

    if backend == "cpu":
        emit("Backend: CPU (сборка из исходников)")
    elif backend == "cuda":
        emit(f"Backend: NVIDIA (CUDA драйвера до {gpu.get('cuda_version')}); индекс: {extra_index}")
    elif backend == "vulkan":
        emit("Backend: Vulkan → prebuilt wheel")

    from engine.env_core.diagnostics import get_python_env_info, format_env_info

    emit(format_env_info(get_python_env_info()))

    if is_resume:
        emit("Повторяю установку в новой копии окружения.")
    _clean_previous_install(site_packages)
    _save_checkpoint("cleaned", {"backend": backend, "cpu": cpu, "gpu": gpu})

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    os.makedirs(PORTABLE_TEMP_DIR, exist_ok=True)
    os.makedirs(PORTABLE_CACHE_DIR, exist_ok=True)
    env["TMPDIR"] = PORTABLE_TEMP_DIR
    env["TEMP"] = PORTABLE_TEMP_DIR
    env["TMP"] = PORTABLE_TEMP_DIR
    env["PIP_CACHE_DIR"] = PORTABLE_CACHE_DIR

    if backend == "cpu":
        cmake_args = build_cmake_args(cpu)
        emit(
            f"Отключаемые наборы инструкций: {cmake_args or '(нет — CPU поддерживает всё нужное)'}"
        )
        if cmake_args:
            env["CMAKE_ARGS"] = cmake_args
        env["CMAKE_BUILD_PARALLEL_LEVEL"] = str(os.cpu_count() or 4)

    cmd = _build_install_cmd(backend, extra_index, site_packages)
    emit(f"Команда установки: {' '.join(cmd)}")
    if not is_resume:
        cmd.append("--no-cache-dir")

    emit("Устанавливаю (это может занять несколько минут)...")
    _save_checkpoint("downloading", {"backend": backend, "cpu": cpu, "gpu": gpu})

    proc = subprocess.Popen(
        cmd,
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.PIPE,
        bufsize=0,
    )

    cancel_stop = threading.Event()

    def cancel_watcher():
        while not cancel_stop.wait(0.2):
            if cancel_cb and cancel_cb():
                # Killing only pip can orphan compiler/build children that still
                # write to the staging directory. Keep the lock and wait for pip
                # and its output to finish before discarding the staged copy.
                try:
                    emit("Отмена запрошена: ожидаю завершения pip и сборки; копия будет отброшена.")
                except Exception:
                    pass
                return

    cancel_thread = threading.Thread(target=cancel_watcher, daemon=True)
    cancel_thread.start()
    watchdog_stop = threading.Event()
    watchdog_thread = None
    if backend == "cpu":
        watchdog_thread = threading.Thread(
            target=_install_watchdog,
            args=(watchdog_stop, progress_cb),
            daemon=True,
        )
        watchdog_thread.start()

    try:
        _read_pip_output(proc, progress_cb)
        proc.wait()
    finally:
        cancel_stop.set()
        cancel_thread.join(timeout=2)
        watchdog_stop.set()
        if watchdog_thread:
            watchdog_thread.join(timeout=2)

    if cancel_cb and cancel_cb():
        raise RuntimeError("Установка отменена")
    if proc.returncode != 0:
        _save_checkpoint("failed", {"returncode": proc.returncode, "backend": backend})
        raise RuntimeError(
            f"pip завершился с кодом {proc.returncode} ({backend}); CPU не устанавливается автоматически"
        )

    _save_checkpoint("verifying", {"backend": backend, "cpu": cpu, "gpu": gpu})
    status = llama_cpp_status(site_packages)
    if not status.get("installed"):
        raise RuntimeError(f"Установка прошла, но импорт не удался: {status.get('error')}")
    status["backend"] = backend
    return status


def uninstall_llama_cpp(progress_cb=None, *, _lock_held=False) -> bool:
    from engine.install_lock import installation
    from engine.staged_install import staged_install
    from engine.install_transaction import EnvironmentTransaction

    with installation("llama uninstall", already_held=_lock_held):
        EnvironmentTransaction(SITE_PACKAGES).recover()
        if os.path.isdir(SITE_PACKAGES):

            def verify(target, _):
                if _llama_entries(target):
                    raise RuntimeError("Файлы llama_cpp не удалены")

            def build(stage):
                _clean_previous_install(stage)
                return True

            staged_install(SITE_PACKAGES, build, verify, progress_cb)
        _clear_checkpoint()
        _clear_installed_backend()
        if progress_cb:
            progress_cb("✅ llama-cpp-python удалён; общие каталоги сохранены.")
        return True
