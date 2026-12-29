# -*- coding: utf-8 -*-
"""
engine/env_core/torch_setup.py — логика установки и проверки PyTorch, Torchaudio, Torchvision.
"""

import os
import sys
import json
import subprocess
import time
import threading
from typing import Optional
from engine.env_core.cpu_gpu import detect_gpu

# Вычисляем корень проекта динамически
_CORE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(_CORE_DIR))

PYTHON_EXE = sys.executable
SITE_PACKAGES = os.path.join(PROJECT_ROOT, "python", "xtts_env", "Lib", "site-packages")
PORTABLE_TEMP_DIR = os.path.join(PROJECT_ROOT, "python", "temp")
PORTABLE_CACHE_DIR = os.path.join(PROJECT_ROOT, "python", "pip_cache")

TORCH_VERSION = "2.2.2"
TORCHAUDIO_VERSION = "2.2.2"
TORCHVISION_VERSION = "0.17.2"

# PyTorch 2.2.2 has official Windows/Linux wheels for CUDA 11.8 and 12.1,
# not 12.8. Do not change the frozen ML stack without XTTS/RVC validation.
TORCH_MIN_CUDA = (12, 1)
TORCH_CUDA_VARIANT = "cu121"

_TORCH_INDEX_URLS = {
    "cu121": "https://download.pytorch.org/whl/cu121",
    # Existing newer installations can still be identified during recovery.
    "cu128": "https://download.pytorch.org/whl/cu128",
    "cpu": "https://download.pytorch.org/whl/cpu",
}

TORCH_CHECKPOINT_PATH = os.path.join(PROJECT_ROOT, ".torch_install_checkpoint.json")
TORCH_INSTALLED_VARIANT_PATH = os.path.join(PROJECT_ROOT, ".torch_installed_variant.json")
TORCH_BROKEN_VARIANTS_PATH = os.path.join(PROJECT_ROOT, ".torch_broken_variants.json")

active_proc = None


def mark_torch_variant_broken(variant: str):
    broken = get_broken_torch_variants()
    broken.add(variant)
    try:
        with open(TORCH_BROKEN_VARIANTS_PATH, "w", encoding="utf-8") as f:
            json.dump(sorted(broken), f)
    except Exception:
        pass


def get_broken_torch_variants() -> set:
    try:
        with open(TORCH_BROKEN_VARIANTS_PATH, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def _save_installed_torch_variant(variant: str):
    try:
        with open(TORCH_INSTALLED_VARIANT_PATH, "w", encoding="utf-8") as f:
            json.dump({"variant": variant, "timestamp": time.time()}, f)
    except Exception:
        pass


def _clear_installed_torch_variant():
    try:
        if os.path.exists(TORCH_INSTALLED_VARIANT_PATH):
            os.remove(TORCH_INSTALLED_VARIANT_PATH)
    except Exception:
        pass


def get_installed_torch_variant() -> Optional[str]:
    try:
        with open(TORCH_INSTALLED_VARIANT_PATH, "r", encoding="utf-8") as f:
            return json.load(f).get("variant")
    except Exception:
        return None


def load_torch_checkpoint() -> dict:
    try:
        with open(TORCH_CHECKPOINT_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_torch_checkpoint(stage: str, meta: dict = None):
    data = {"stage": stage, "timestamp": time.time(), "meta": meta or {}}
    try:
        with open(TORCH_CHECKPOINT_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def clear_torch_checkpoint():
    try:
        if os.path.exists(TORCH_CHECKPOINT_PATH):
            os.remove(TORCH_CHECKPOINT_PATH)
    except Exception:
        pass


def _parse_cuda_version(cuda_version: str):
    if not cuda_version:
        return None
    try:
        parts = cuda_version.strip().split(".")
        return (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
    except Exception:
        return None


def _pick_torch_variant(gpu_info: dict) -> tuple:
    from engine.settings_store import load_settings

    if load_settings().get("torch_device_preference") == "cpu":
        return "cpu", _TORCH_INDEX_URLS["cpu"]
    gpu = gpu_info or {}
    reported = _parse_cuda_version(gpu.get("cuda_version"))
    if gpu.get("vendor") == "nvidia" and reported and reported >= TORCH_MIN_CUDA:
        return TORCH_CUDA_VARIANT, _TORCH_INDEX_URLS[TORCH_CUDA_VARIANT]
    return "cpu", _TORCH_INDEX_URLS["cpu"]


def _clean_previous_torch_install(progress_cb=None) -> list:
    """
    Удаляет папки предыдущей установки torch/torchaudio/torchvision/
    functorch/triton/nvidia_* из site-packages.

    Возвращает список путей, которые не удалось удалить (например,
    залоченные .pyd/.dll живым процессом). Раньше такие сбои проглатывались
    полностью молча: shutil.rmtree(..., ignore_errors=True) не поднимает
    исключение вообще, поэтому внешний try/except ничего не ловил —
    частично удалённая папка потом ломала последующую pip-установку с
    трудноотличимой на первый взгляд ошибкой (WinError 5 внутри
    _handle_target_dir, уже на стороне pip, а не здесь).
    """
    import shutil

    failed = []
    if not os.path.isdir(SITE_PACKAGES):
        return failed
    prefixes = ("torch", "functorch", "triton", "nvidia_")
    for name in os.listdir(SITE_PACKAGES):
        if name.lower().startswith(prefixes):
            full = os.path.join(SITE_PACKAGES, name)
            try:
                if os.path.isdir(full):
                    shutil.rmtree(full)
                elif os.path.isfile(full):
                    os.remove(full)
            except Exception as e:
                failed.append(name)
                if progress_cb:
                    progress_cb(
                        f"⚠️ Не удалось удалить {name} (вероятно, залочен запущенным процессом): {e}"
                    )
    return failed


def _build_torch_install_cmd(index_url: str, site_packages: str) -> list:
    return [
        PYTHON_EXE,
        "-m",
        "pip",
        "install",
        f"torch=={TORCH_VERSION}",
        f"torchaudio=={TORCHAUDIO_VERSION}",
        f"torchvision=={TORCHVISION_VERSION}",
        "--index-url",
        index_url,
        "--target",
        site_packages,
        "--upgrade",
        "--constraint",
        os.path.join(PROJECT_ROOT, "requirements.txt"),
    ]


def torch_status(site_packages: str = None) -> dict:
    # A subprocess prevents an already imported torch from masking replacement.
    # Restrict all dependencies to this target, not the host or another stack.
    from engine.rvc_environment import ISOLATION_BOOTSTRAP

    probe = r"""import sys, json, os
sys.path.insert(0, sys.argv[1])
result = {'installed': False, 'cuda_available': False, 'error': None}
try:
    import torch, torchaudio, torchvision
    target = os.path.realpath(sys.argv[1])
    for module in (torch, torchaudio, torchvision):
        if os.path.commonpath([target, os.path.realpath(module.__file__)]) != target:
            raise RuntimeError(module.__name__ + ' импортирован вне целевого окружения: ' + str(module.__file__))
    result.update(installed=True, path=torch.__file__, version=torch.__version__,
                  torchaudio_version=torchaudio.__version__, torchvision_version=torchvision.__version__,
                  cuda_runtime=torch.version.cuda, cuda_available=torch.cuda.is_available())
    if result['cuda_available']:
        result['gpu_name'] = torch.cuda.get_device_name(0)
        result['compute_capability'] = list(torch.cuda.get_device_capability(0))
        result['architectures'] = torch.cuda.get_arch_list()
        try:
            x = torch.ones(1, device='cuda') + 1
            torch.cuda.synchronize()
            result['cuda_kernel_ok'] = x.item() == 2
        except Exception as e:
            result['cuda_kernel_ok'] = False
            result['cuda_error'] = str(e)
except Exception as e:
    result['error'] = str(e)
print('TORCH_STATUS=' + json.dumps(result))
"""
    try:
        proc = subprocess.run(
            [
                PYTHON_EXE,
                "-I",
                "-S",
                "-c",
                ISOLATION_BOOTSTRAP + probe,
                site_packages or SITE_PACKAGES,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        for line in (proc.stdout or "").splitlines():
            if proc.returncode == 0 and line.startswith("TORCH_STATUS="):
                status = json.loads(line[len("TORCH_STATUS=") :])
                versions = {
                    "version": TORCH_VERSION,
                    "torchaudio_version": TORCHAUDIO_VERSION,
                    "torchvision_version": TORCHVISION_VERSION,
                }
                status["versions_match"] = bool(status.get("installed")) and all(
                    str(status.get(key, "")).split("+")[0] == version
                    for key, version in versions.items()
                )
                return status
        error = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
    except Exception as exc:
        error = str(exc)
    return {
        "installed": False,
        "path": None,
        "version": None,
        "cuda_available": False,
        "error": error,
    }


_install_guard = threading.Lock()
_cancel_requested = threading.Event()


def _clean_staged_torch(stage):
    """Remove old torch family from the disposable copy, not unrelated torchcrepe etc."""
    import shutil

    for name in os.listdir(stage):
        lower = name.lower()
        if not any(
            lower == pkg or lower.startswith(pkg + "-") or lower.startswith(pkg + ".")
            for pkg in ("torch", "torchaudio", "torchvision", "torchgen", "functorch")
        ):
            continue
        path = os.path.join(stage, name)
        if os.path.isdir(path):
            shutil.rmtree(path)
        else:
            os.unlink(path)


def _validate_torch_status(status, variant):
    expected = {
        "version": TORCH_VERSION,
        "torchaudio_version": TORCHAUDIO_VERSION,
        "torchvision_version": TORCHVISION_VERSION,
    }
    if not status.get("installed") or any(
        str(status.get(k, "")).split("+")[0] != v for k, v in expected.items()
    ):
        raise RuntimeError(f"Проверка установленных библиотек не прошла: {status}")
    runtime = status.get("cuda_runtime")
    if variant == "cpu" and runtime:
        raise RuntimeError(f"Установлен CUDA runtime вместо CPU: {runtime}")
    if variant != "cpu" and (
        runtime != "12.1" or not status.get("cuda_available") or not status.get("cuda_kernel_ok")
    ):
        raise RuntimeError(
            f"CUDA не прошла проверку: {status}. CPU автоматически не устанавливается."
        )


def install_torch(
    progress_cb=None, resume: bool = False, variant: str = None, *, _lock_held=False
) -> dict:
    from engine.install_lock import installation

    with installation("torch", already_held=_lock_held):
        return _install_torch_locked(progress_cb=progress_cb, resume=resume, variant=variant)


def _install_torch_locked(progress_cb=None, resume: bool = False, variant: str = None) -> dict:
    """Install in an isolated copy, verify, then promote with a recoverable journal."""
    from engine.env_core.diagnostics import _read_pip_output
    from engine.install_transaction import EnvironmentTransaction
    import tempfile

    def emit(line):
        if progress_cb:
            progress_cb(line)

    if not _install_guard.acquire(blocking=False):
        raise RuntimeError("Установка torch уже выполняется")
    try:
        _cancel_requested.clear()
        transaction = EnvironmentTransaction(SITE_PACKAGES)
        transaction.recover()
        gpu = detect_gpu()
        if variant is None:
            variant, _ = _pick_torch_variant(gpu)
            if variant == "cpu" and gpu.get("vendor") == "nvidia":
                from engine.settings_store import load_settings

                if load_settings().get("torch_device_preference", "gpu") != "cpu":
                    raise RuntimeError(
                        "Найден NVIDIA GPU, но возможности драйвера не подтверждают CUDA 12.1; автоматическая замена на CPU отменена"
                    )
        # An old checkpoint is not authority to install an obsolete stack.
        if variant not in ("cpu", TORCH_CUDA_VARIANT):
            raise RuntimeError(
                f"Неподдерживаемый вариант {variant}; доступны cpu и {TORCH_CUDA_VARIANT}"
            )
        if variant != "cpu":
            reported = _parse_cuda_version(gpu.get("cuda_version"))
            if gpu.get("vendor") != "nvidia" or not reported or reported < TORCH_MIN_CUDA:
                raise RuntimeError(
                    "Для CUDA 12.1 нужен обнаруженный NVIDIA GPU и совместимый драйвер (nvidia-smi CUDA >= 12.1)"
                )
            capability = gpu.get("compute_capability")
            if not capability:
                raise RuntimeError(
                    "Не удалось определить compute capability NVIDIA GPU; установка CUDA остановлена до проверки совместимости"
                )
            if tuple(capability) >= (10, 0):
                raise RuntimeError(
                    "Этот GPU слишком новый для замороженного PyTorch 2.2.2/CUDA 12.1; обновление стека XTTS/RVC требует отдельной проверки"
                )
        index = _TORCH_INDEX_URLS[variant]
        emit(f"Вариант torch: {variant}; индекс: {index}")
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        os.makedirs(PORTABLE_TEMP_DIR, exist_ok=True)
        os.makedirs(PORTABLE_CACHE_DIR, exist_ok=True)
        env.update(
            TMPDIR=PORTABLE_TEMP_DIR,
            TEMP=PORTABLE_TEMP_DIR,
            TMP=PORTABLE_TEMP_DIR,
            PIP_CACHE_DIR=PORTABLE_CACHE_DIR,
        )

        def run(cmd):
            global active_proc
            if _cancel_requested.is_set():
                raise RuntimeError("Установка отменена")
            proc = subprocess.Popen(
                cmd,
                cwd=PROJECT_ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE,
                bufsize=0,
            )
            active_proc = proc
            try:
                if _cancel_requested.is_set():
                    proc.terminate()
                _read_pip_output(proc, progress_cb)
                proc.wait()
            finally:
                active_proc = None
            if _cancel_requested.is_set():
                raise RuntimeError("Установка отменена; исходное окружение не изменено")
            if proc.returncode:
                raise RuntimeError(f"pip завершился с кодом {proc.returncode}")

        # Fetch all dependencies before touching the target. --no-deps would omit
        # NVIDIA runtime wheels on Linux. Constraints protect the project's pins.
        with tempfile.TemporaryDirectory(prefix="torch-wheels-", dir=PORTABLE_TEMP_DIR) as wheels:
            specs = [
                f"torch=={TORCH_VERSION}",
                f"torchaudio=={TORCHAUDIO_VERSION}",
                f"torchvision=={TORCHVISION_VERSION}",
            ]
            constraints = ["--constraint", os.path.join(PROJECT_ROOT, "requirements.txt")]
            emit("Скачиваю совместимые колёса и зависимости до изменения окружения...")
            save_torch_checkpoint("downloading", {"variant": variant})
            run(
                [
                    PYTHON_EXE,
                    "-m",
                    "pip",
                    "download",
                    *specs,
                    "--index-url",
                    index,
                    "--dest",
                    wheels,
                    *constraints,
                ]
            )
            try:
                emit("Создаю отдельную копию окружения (потребуется дополнительное место)...")
                stage = transaction.prepare()
                if _cancel_requested.is_set():
                    raise RuntimeError("Установка отменена")
                _clean_staged_torch(stage)
                emit("Устанавливаю библиотеки в копию окружения...")
                save_torch_checkpoint("installing", {"variant": variant})
                run(
                    [
                        PYTHON_EXE,
                        "-m",
                        "pip",
                        "install",
                        *specs,
                        "--no-index",
                        "--find-links",
                        wheels,
                        "--target",
                        stage,
                        "--upgrade",
                        *constraints,
                    ]
                )
                emit("Проверяю копию: версии, импорты и CUDA kernel...")
                _validate_torch_status(torch_status(stage), variant)
                if _cancel_requested.is_set():
                    raise RuntimeError("Установка отменена")
                emit("Применяю проверенное окружение; не закрывайте приложение...")
                transaction.promote()
                status = torch_status()
                _validate_torch_status(status, variant)
                if _cancel_requested.is_set():
                    raise RuntimeError("Установка отменена")
                transaction.commit()
            except BaseException as exc:
                try:
                    transaction.recover()
                except Exception as rollback_exc:
                    raise RuntimeError(
                        f"Установка прервана: {exc}. Автоматическое восстановление не удалось: {rollback_exc}. "
                        f"Не удаляйте журнал и резервную копию в {transaction.parent}; закройте процессы и перезапустите."
                    ) from exc
                raise
        clear_torch_checkpoint()
        _save_installed_torch_variant(variant)
        emit(f"✅ torch ({variant}) проверен.")
        return status
    finally:
        _install_guard.release()


def uninstall_torch(progress_cb=None, *, _lock_held=False) -> bool:
    from engine.install_lock import installation
    from engine.install_transaction import EnvironmentTransaction
    from engine.staged_install import staged_install

    with installation("torch uninstall", already_held=_lock_held):
        EnvironmentTransaction(SITE_PACKAGES).recover()
        if os.path.isdir(SITE_PACKAGES):

            def build(stage):
                _clean_staged_torch(stage)
                return True

            def verify(target, _):
                packages = ("torch", "torchaudio", "torchvision", "torchgen", "functorch")
                for name in os.listdir(target):
                    lower = name.lower()
                    if any(
                        lower == p or lower.startswith(p + "-") or lower.startswith(p + ".")
                        for p in packages
                    ):
                        raise RuntimeError("Файлы torch не удалены")

            staged_install(SITE_PACKAGES, build, verify, progress_cb)
        clear_torch_checkpoint()
        _clear_installed_torch_variant()
        if progress_cb:
            progress_cb("✅ torch удалён; общие CUDA-зависимости сохранены.")
        return True


def cancel_install_torch() -> bool:
    _cancel_requested.set()
    proc = active_proc
    if proc is not None:
        try:
            proc.terminate()
            return True
        except Exception:
            return False
    return _install_guard.locked()


def clean_torch_cache() -> bool:
    from engine.install_lock import installation

    with installation("torch cache cleanup"):
        return _clean_torch_cache()


def _clean_torch_cache() -> bool:
    import shutil

    cleaned = False
    for path in (PORTABLE_TEMP_DIR, PORTABLE_CACHE_DIR):
        if os.path.exists(path):
            try:
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    os.remove(path)
                cleaned = True
                print(f"[Torch Setup] Очищен путь: {path}")
            except Exception as e:
                print(f"[Torch Setup] Ошибка при очистке {path}: {e}")
    clear_torch_checkpoint()
    return cleaned
