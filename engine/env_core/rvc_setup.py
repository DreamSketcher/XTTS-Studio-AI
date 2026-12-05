# -*- coding: utf-8 -*-
"""
engine/env_core/rvc_setup.py — логика установки и проверки rvc-python и fairseq.
"""

import os
import re
import sys
import subprocess
import shutil
import hashlib
import tempfile
import urllib.request
from engine.paths import BASE_DIR

PYTHON_EXE = sys.executable
SITE_PACKAGES = os.path.join(BASE_DIR, "python", "xtts_env", "Lib", "site-packages")
PORTABLE_TEMP_DIR = os.path.join(BASE_DIR, "python", "temp")
PORTABLE_CACHE_DIR = os.path.join(BASE_DIR, "python", "pip_cache")


# Third-party wheel builds for Windows, fixed to one published release and bytes.
_FAIRSEQ_RELEASE = "https://github.com/gdiaz384/fairseq/releases/download/v0.12.2.2024Feb07/"
_FAIRSEQ_WHEELS = {
    "3.10": (
        "fairseq-0.12.2-cp310-cp310-win_amd64.whl",
        "482101a505803d3aa1dca3004281c297883ef4c82387251035d1f96814ee7be5",
    ),
    "3.11": (
        "fairseq-0.12.3.1-cp311-cp311-win_amd64.whl",
        "515f6b9e9cfd2d14c16eb6c25f60df2c48335a01b6a51da78f1776b6317a528f",
    ),
    "3.12": (
        "fairseq-0.12.3.1-cp312-cp312-win_amd64.whl",
        "ce2c95ed7684510eba649c75256a64bea86f6299e2ddefd99cf12820f6d475e7",
    ),
}


_RVC_WHEEL = "rvc_python-0.1.5-py3-none-any.whl"
_RVC_WHEEL_URL = (
    "https://files.pythonhosted.org/packages/ab/3f/51045f6ea89ceda7026b89c1cfcac8f0128b1de00bfeb98ff29fba1def33/"
    + _RVC_WHEEL
)
_RVC_WHEEL_SHA256 = "d2dfd7e20e32062952382b0846979f5cde5f319266dee0599136349f5b521ab0"


def _download_verified_wheel(url, name, expected, cache_dir, progress_cb=None):
    """Download and verify the pinned wheel before pip is allowed to read it."""
    os.makedirs(cache_dir, exist_ok=True)
    destination = os.path.join(cache_dir, name)

    def valid(path):
        try:
            digest = hashlib.sha256()
            with open(path, "rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
            return digest.hexdigest() == expected
        except OSError:
            return False

    if valid(destination):
        return destination
    fd, temp = tempfile.mkstemp(prefix="verified-wheel-", suffix=".part", dir=cache_dir)
    try:
        if progress_cb:
            progress_cb(f"Скачиваю {name} и проверяю SHA-256...")
        request = urllib.request.Request(url, headers={"User-Agent": "XTTS-Studio-AI"})
        with os.fdopen(fd, "wb") as output:
            fd = None
            with urllib.request.urlopen(request, timeout=60) as response:
                shutil.copyfileobj(response, output, length=1024 * 1024)
        if not valid(temp):
            raise RuntimeError(f"SHA-256 wheel {name} не совпадает")
        os.replace(temp, destination)
        return destination
    finally:
        if fd is not None:
            os.close(fd)
        if os.path.exists(temp):
            os.remove(temp)


def _download_fairseq_wheel(py_ver, cache_dir, progress_cb=None):
    if py_ver not in _FAIRSEQ_WHEELS:
        raise RuntimeError(f"Нет проверенной Windows-сборки fairseq для Python {py_ver}")
    name, expected = _FAIRSEQ_WHEELS[py_ver]
    return _download_verified_wheel(_FAIRSEQ_RELEASE + name, name, expected, cache_dir, progress_cb)


def _build_rvc_constraints(frozen_reqs: dict, site_packages: str) -> list:
    """
    Строит список строк для constraint-файла установки зависимостей RVC.

    Каждая зафиксированная в requirements.txt зависимость пинится к ТОЙ
    версии, что реально установлена в целевом site-packages (включая суффикс
    сборки +cu128 / +cpu). Если пакет ещё не установлен — берётся версия из
    requirements.txt.

    Зачем: раньше requirements.txt жёстко пинил torch==2.11.0+cu128, тогда как
    в целевом окружении мог уже стоять torch 2.11.0+cpu (или наоборот). Из-за
    этого несовпадения варианта сборки pip считал установленный torch «не
    подходящим» под constraint и перетягивал 2.7 ГБ заново при каждой
    установке RVC. Теперь requirements.txt нейтральный (без суффикса), а
    динамический пин ровно к установленной сборке убирает этот конфликт —
    уже стоящий torch считается удовлетворённым и не качается.
    """
    import importlib.metadata as ilm

    def normalize(name):
        return re.sub(r"[-_.]+", "-", name).lower()

    installed = {}
    for dist in ilm.distributions(path=[str(site_packages)]):
        name = dist.metadata.get("Name")
        if name:
            installed[normalize(name)] = dist.version
    return [
        f"{name}=={installed[normalize(name)]}" if normalize(name) in installed else spec
        for name, spec in frozen_reqs.items()
    ]


def _detect_installed_torch_variant(site_packages: str):
    """Read only target metadata, never an unrelated host Python installation."""
    import importlib.metadata as ilm

    for dist in ilm.distributions(path=[str(site_packages)]):
        if (dist.metadata.get("Name") or "").lower() != "torch":
            continue
        installed = dist.version
        match = re.search(r"\+(cu\d+)", installed.lower())
        return match.group(1) if match else "cpu"
    return None


def _fallback_cuda_available() -> bool:
    """Запасной детект NVIDIA-GPU, если недоступен основной механизм проекта."""
    try:
        proc = subprocess.run(
            ["nvidia-smi"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return True
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            out = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_VideoController | "
                    "Where-Object { $_.Name -match 'NVIDIA' } | Measure-Object | "
                    "Select-Object -ExpandProperty Count",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if out.returncode == 0 and out.stdout.strip() not in ("", "0"):
                return True
        except Exception:
            pass
    return False


def detect_torch_build(site_packages: str):
    """
    Возвращает (build_tag, index_url) для установки torch, переиспользуя
    ЕДИНУЮ логику выбора сборки из engine.env_core.torch_setup, чтобы RVC-путь
    и базовая установка torch всегда выбирали один и тот же вариант:
      - если torch уже стоит — берём его сборку (+cu128 / +cpu);
      - иначе — ту же логику, что у базовой установки (настройка
        torch_device_preference, наличие NVIDIA-GPU и версия CUDA,
        список «битых» вариантов). Это гарантирует адаптивность под
        любой вариант без ручного переключения.
    """
    from engine.env_core.torch_setup import _TORCH_INDEX_URLS

    installed = _detect_installed_torch_variant(site_packages)
    if installed:
        if installed not in _TORCH_INDEX_URLS:
            raise RuntimeError(f"Неизвестная сборка torch: {installed}")
        return (installed, _TORCH_INDEX_URLS[installed])

    # torch ещё не стоит — делегируем выбор базовому установщику torch.
    try:
        from engine.env_core.torch_setup import _pick_torch_variant
        from engine.env_core.cpu_gpu import detect_gpu

        variant, index_url = _pick_torch_variant(detect_gpu())
        return (variant, index_url)
    except Exception:
        pass

    # Never guess a CUDA index when selection fails.
    raise RuntimeError("Не удалось определить совместимую сборку torch для RVC")


def _run_pip_capture(cmd, env, progress_cb=None):
    """Запускает pip, стримит вывод в progress_cb и возвращает (returncode, текст)."""
    from engine.env_core.diagnostics import _read_pip_output

    proc = subprocess.Popen(
        cmd,
        cwd=BASE_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.PIPE,
        bufsize=0,
    )
    buf = []

    def _cb(line):
        buf.append(line)
        if progress_cb:
            progress_cb(line)

    _read_pip_output(proc, _cb)
    proc.wait()
    return proc.returncode, "\n".join(buf)


def _read_requires_dist(dist_name: str, site_packages=None) -> list:
    """Читает Requires-Dist из установленного dist-info пакета dist_name."""
    site_packages = site_packages or SITE_PACKAGES
    dist_info_dirs = [
        d
        for d in os.listdir(site_packages)
        if d.lower().startswith(dist_name.lower() + "-") and d.endswith(".dist-info")
    ]
    if not dist_info_dirs:
        return []
    metadata_path = os.path.join(site_packages, sorted(dist_info_dirs)[-1], "METADATA")
    deps = []
    try:
        with open(metadata_path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return []
    for line in text.splitlines():
        m = re.match(r"^Requires-Dist:\s*(.+)$", line.strip(), re.IGNORECASE)
        if not m:
            continue
        spec = m.group(1).strip()
        if "extra ==" in spec:
            continue
        deps.append(spec.split(";")[0].strip())
    return deps


def _install_with_retry(cmd, env, progress_cb=None):
    """
    Запускает pip install с отказоустойчивостью к блокировкам файлов Windows:
    при ошибке доступа (WinError 5 / PermissionError) повторяет БЕЗ --upgrade,
    чтобы не перезаписывать залоченные .pyd запущенного приложения.
    Возвращает (returncode, текст_вывода).
    """
    rc, output = _run_pip_capture(cmd, env, progress_cb)
    if rc != 0 and (
        "PermissionError" in output
        or "WinError 5" in output
        or "Access is denied" in output
        or "Отказано" in output
    ):
        if progress_cb:
            progress_cb(
                "⚠️ pip не смог перезаписать залоченные .pyd (приложение запущено). "
                "Повторяю установку без --upgrade — уже стоящие пакеты будут пропущены."
            )
        cmd2 = [c for c in cmd if c != "--upgrade"]
        rc, output = _run_pip_capture(cmd2, env, progress_cb)
    return rc, output


def rvc_status(site_packages=None) -> dict:
    """Probe the actual target, never a host/environment fallback."""
    target = site_packages or SITE_PACKAGES
    probe = """import os, sys
sys.path.insert(0, sys.argv[1])
try:
    import rvc_python.infer as module
    if os.path.commonpath([os.path.realpath(sys.argv[1]), os.path.realpath(module.__file__)]) != os.path.realpath(sys.argv[1]):
        raise RuntimeError('rvc_python импортирован вне целевого окружения')
    assert module.RVCInference
    print('RVC_OK')
except Exception as e:
    print('RVC_FAIL=' + str(e))
"""
    try:
        proc = subprocess.run(
            [PYTHON_EXE, "-c", probe, target], capture_output=True, text=True, timeout=90
        )
        lines = (proc.stdout or "").splitlines()
        if proc.returncode == 0 and "RVC_OK" in lines:
            return {"installed": True, "error": None}
        error = next((line[9:] for line in lines if line.startswith("RVC_FAIL=")), None)
        return {
            "installed": False,
            "error": error or (proc.stderr or proc.stdout or "не импортируется").strip(),
        }
    except Exception as exc:
        return {"installed": False, "error": str(exc)}


def _baseline_versions(site_packages, requirements):
    """Collect versions of already installed pinned distributions in this target only."""
    from engine.env_core._metadata import target_distributions

    normalize = lambda name: re.sub(r"[-_.]+", "-", name).lower()  # noqa: E731
    pinned = {normalize(name) for name, spec in requirements.items() if "==" in spec}
    result = {}
    if not os.path.isdir(site_packages):
        return result
    for dist in target_distributions(site_packages):
        name = dist.metadata.get("Name")
        if name and normalize(name) in pinned:
            result.setdefault(normalize(name), []).append(dist.version)
    return {name: tuple(sorted(versions)) for name, versions in result.items()}


def install_rvc(
    progress_cb=None, *, _lock_held=False, cancel_event=None, force_repair=False
) -> dict:
    from engine.install_lock import installation
    from engine.staged_install import staged_install
    from engine.env_core.torch_setup import torch_status
    from engine.env_core.diagnostics import parse_requirements_txt

    with installation("rvc", already_held=_lock_held):
        from engine.install_transaction import EnvironmentTransaction

        EnvironmentTransaction(SITE_PACKAGES).recover()
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Установка RVC отменена")

        def probe(kind, target):
            if cancel_event is None:
                return rvc_status(target) if kind == "rvc" else torch_status(target)
            import json
            from engine.cancellable_process import run_cancellable

            script = (
                "import sys,json; sys.path.insert(0,sys.argv[1]); "
                "from engine.env_core.rvc_setup import rvc_status; "
                "from engine.env_core.torch_setup import torch_status; "
                "result=(rvc_status if sys.argv[2]=='rvc' else torch_status)(sys.argv[3]); "
                "print('RVC_PROBE_JSON='+json.dumps(result),flush=True)"
            )
            results = []

            def capture(line):
                if line.startswith("RVC_PROBE_JSON="):
                    results.append(json.loads(line[len("RVC_PROBE_JSON=") :]))
                elif progress_cb:
                    progress_cb(line)

            run_cancellable(
                [PYTHON_EXE, "-u", "-c", script, BASE_DIR, kind, str(target)],
                cwd=BASE_DIR,
                env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                cancel_event=cancel_event,
                progress_cb=capture,
            )
            if len(results) != 1:
                raise RuntimeError("Не удалось получить результат проверки окружения RVC")
            return results[0]

        if not force_repair and os.path.isdir(os.path.join(SITE_PACKAGES, "rvc_python")):
            existing = probe("rvc", SITE_PACKAGES)
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Установка RVC отменена")
            if existing.get("installed"):
                if progress_cb:
                    progress_cb(
                        "RVC уже установлен и проверен; копирование окружения не требуется."
                    )
                return existing
        before = probe("torch", SITE_PACKAGES) if cancel_event else torch_status()
        requirements = parse_requirements_txt()
        baseline = _baseline_versions(SITE_PACKAGES, requirements)

        def verify(target, _result):
            after_baseline = _baseline_versions(target, requirements)
            changed = [
                name for name, versions in baseline.items() if after_baseline.get(name) != versions
            ]
            if changed:
                raise RuntimeError(
                    "Установка RVC изменила версии базовых пакетов: " + ", ".join(sorted(changed))
                )

            status = probe("rvc", target)
            if not status.get("installed"):
                raise RuntimeError(f"RVC не прошёл проверку: {status.get('error')}")
            if before.get("installed"):
                after = probe("torch", target)
                fields = ("version", "torchaudio_version", "torchvision_version", "cuda_runtime")
                if not after.get("installed") or any(before.get(k) != after.get(k) for k in fields):
                    raise RuntimeError("Установка RVC изменила или повредила рабочий PyTorch")
                if before.get("cuda_kernel_ok") and not after.get("cuda_kernel_ok"):
                    raise RuntimeError("После установки RVC проверка CUDA больше не проходит")

        def build(stage):
            if cancel_event is None:
                return _install_rvc(progress_cb, stage)
            from engine.cancellable_process import run_cancellable

            # A dedicated process group lets cancellation stop pip and its child
            # builds before the transaction rolls back the disposable copy.
            script = (
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "from engine.env_core.rvc_setup import _install_rvc; "
                "_install_rvc(lambda line: print(line, flush=True), sys.argv[2])"
            )
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
            run_cancellable(
                [PYTHON_EXE, "-u", "-c", script, BASE_DIR, stage],
                cwd=BASE_DIR,
                env=env,
                cancel_event=cancel_event,
                progress_cb=progress_cb,
            )
            return {"installed": True}

        try:
            return staged_install(
                SITE_PACKAGES,
                build,
                verify,
                progress_cb,
                cancel_cb=cancel_event.is_set if cancel_event else None,
            )
        except Exception as exc:
            from engine.cancellable_process import ProcessTreeStopError

            if (
                cancel_event
                and cancel_event.is_set()
                and not isinstance(exc, ProcessTreeStopError)
                and "Откат не выполнен" not in str(exc)
            ):
                raise InterruptedError(
                    "Установка RVC отменена; исходное окружение сохранено"
                ) from exc
            raise


def _install_rvc(progress_cb=None, site_packages=None) -> dict:
    """
    Устанавливает пакет rvc-python во встроенное окружение site-packages.
    На Windows автоматически обходит проблему компиляции fairseq, устанавливая prebuilt wheel.
    """
    site_packages = site_packages or SITE_PACKAGES
    from engine.env_core.diagnostics import (
        _read_pip_output,
        clear_diagnostics_cache,
        parse_requirements_txt,
    )
    from engine.logging_utils import write_log

    # This runs before the GUI on Windows; importing it could lock native DLLs.
    from engine.install_lock import INSTALL_LOCK

    def _can_clear_diagnostics_cache():
        return not INSTALL_LOCK.running

    def emit(line):
        write_log(line)
        if progress_cb:
            progress_cb(line)

    emit("Начинаю установку rvc-python во встроенное окружение...")

    # Принудительно очищаем кэш перед установкой (только если нет активной установки/восстановления)
    if _can_clear_diagnostics_cache():
        clear_diagnostics_cache()
    _uninstall_rvc(progress_cb, site_packages)

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    os.makedirs(PORTABLE_TEMP_DIR, exist_ok=True)
    os.makedirs(PORTABLE_CACHE_DIR, exist_ok=True)
    env["TMPDIR"] = PORTABLE_TEMP_DIR
    env["TEMP"] = PORTABLE_TEMP_DIR
    env["TMP"] = PORTABLE_TEMP_DIR
    env["PIP_CACHE_DIR"] = PORTABLE_CACHE_DIR
    # pip при install --target не считает пакеты, уже лежащие в целевой папке,
    # "установленными" — он ориентируется на sys.path интерпретатора, которым
    # его вызвали, а site_packages туда не входит (используется отдельный
    # PYTHON_EXE, не сам интерпретатор venv). Из-за этого любая транзитивная
    # ссылка на torch/torchaudio/librosa заставляла pip качать их заново,
    # хотя они уже стоят. Добавляем site_packages в PYTHONPATH, чтобы pip
    # увидел уже установленные пакеты через sys.path и не трогал их.
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = site_packages + (
        os.pathsep + existing_pythonpath if existing_pythonpath else ""
    )

    # ── Восстановление numpy до зафиксированной версии ──
    # Предыдущие попытки установки зависимостей RVC без --no-deps могли
    # частично затереть numpy более новой версией поверх старой (pip install
    # --target не делает чистое удаление перед установкой — файлы разных
    # версий смешиваются в одной папке). Форсированно переустанавливаем
    # numpy строго той версии, что зафиксирована в requirements.txt,
    # с --force-reinstall --no-deps, чтобы гарантированно вычистить любые
    # смешанные/битые файлы перед тем как продолжать.
    frozen_reqs = parse_requirements_txt()
    numpy_spec = frozen_reqs.get("numpy", "numpy==1.26.4")
    emit(f"Восстанавливаю numpy ({numpy_spec}) на случай порчи предыдущими попытками...")
    cmd_numpy = [
        PYTHON_EXE,
        "-m",
        "pip",
        "install",
        numpy_spec,
        "--target",
        site_packages,
        "--upgrade",
        "--force-reinstall",
        "--no-deps",
        # Без --no-cache-dir: pip возьмёт уже скачанный wheel из
        # PIP_CACHE_DIR (python/pip_cache) вместо повторной закачки.
    ]
    try:
        proc = subprocess.Popen(
            cmd_numpy,
            cwd=BASE_DIR,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.PIPE,
            bufsize=0,
        )
        _read_pip_output(proc, progress_cb)
        proc.wait()
        if proc.returncode == 0:
            emit("✅ numpy восстановлен до зафиксированной версии.")
        else:
            emit("⚠️ Не удалось восстановить numpy — продолжаю, но возможны проблемы.")
    except Exception as numpy_err:
        emit(f"⚠️ Ошибка при восстановлении numpy: {numpy_err}")

    # Windows prebuilt wheel bypass
    fairseq_wheel_installed = False
    if sys.platform == "win32":
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
        wheel_path = _download_fairseq_wheel(py_ver, PORTABLE_CACHE_DIR, progress_cb=progress_cb)
        emit(f"Устанавливаю проверенный Windows fairseq wheel: {os.path.basename(wheel_path)}")
        cmd_wheel = [
            PYTHON_EXE,
            "-m",
            "pip",
            "install",
            wheel_path,
            "--target",
            site_packages,
            "--upgrade",
            "--no-deps",
        ]
        rc, _ = _run_pip_capture(cmd_wheel, env, progress_cb)
        if rc != 0:
            raise RuntimeError(f"Не удалось установить Windows fairseq wheel (код {rc})")
        fairseq_wheel_installed = True
        emit("✅ Проверенный Windows wheel fairseq установлен.")

    # ── Установка rvc-python: --no-deps + отдельная установка его реальных зависимостей ──
    # Раньше зависимости (av, faiss-cpu, ...) ставились по одной вручную —
    # тупиковый путь, заранее нельзя знать полный список. Потом пробовали
    # отдать резолвинг зависимостей самому pip через --constraint — тоже
    # тупик, но по двум независимым причинам сразу:
    #   1. rvc-python сам пинует numpy<=1.25.3 (у нас зафиксирован 1.26.4);
    #   2. rvc-python пинует fairseq==0.12.2, который тянет omegaconf==2.0.6,
    #      а у ВСЕХ версий omegaconf 2.0.x (2.0.3–2.0.6) битые метаданные
    #      (".* suffix can only be used with == or != operators" в PyYAML)
    #      — современный pip (>=24.1) их просто отбраковывает при чтении,
    #      это не конфликт версий, а неразбираемый пакет, никаким
    #      constraints-файлом это не обойти.
    #
    # Поэтому: ставим сам rvc-python с --no-deps (пропускаем оба пина),
    # а его РЕАЛЬНЫЙ список зависимостей читаем из уже установленного
    # dist-info/METADATA (Requires-Dist) — это не наша догадка по логам,
    # а то, что сам пакет объявляет. fairseq из общего пакетного вызова
    # исключаем всегда (он идёт своим путём — либо уже стоит через prebuilt
    # wheel выше, либо, если wheel не встал, ставится отдельно чуть ниже
    # через --no-deps, см. fairseq_wheel_installed). С остальных зависимостей
    # снимаем любой точный "==" пин (см. ниже) — у rvc-python они системно
    # старые и тянут несовместимо низкие потолки numpy (сначала это была
    # omegaconf==2.0.6 с битыми метаданными, потом faiss-cpu==1.7.3 с
    # numpy<=1.23.5 — вероятно, всплывут и другие, если появятся новые
    # версии rvc-python с новыми пинами).
    emit("Устанавливаю rvc-python (--no-deps, зависимости разберём отдельно)...")
    rvc_wheel = _download_verified_wheel(
        _RVC_WHEEL_URL, _RVC_WHEEL, _RVC_WHEEL_SHA256, PORTABLE_CACHE_DIR, progress_cb
    )
    cmd_rvc = [
        PYTHON_EXE,
        "-m",
        "pip",
        "install",
        rvc_wheel,
        "--target",
        site_packages,
        "--upgrade",
        "--no-deps",
    ]
    emit(f"Команда установки RVC: {' '.join(cmd_rvc)}")
    proc = subprocess.Popen(
        cmd_rvc,
        cwd=BASE_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.PIPE,
        bufsize=0,
    )
    _read_pip_output(proc, progress_cb)
    proc.wait()
    if proc.returncode != 0:
        if _can_clear_diagnostics_cache():
            clear_diagnostics_cache()
        emit(f"❌ Ошибка при установке rvc-python: pip завершился с кодом {proc.returncode}")
        raise RuntimeError(f"pip завершился с кодом {proc.returncode}")

    _restore_rvc_assets(site_packages)

    # Читаем реальные Requires-Dist из только что установленного dist-info.
    extra_deps = []
    fairseq_spec = None
    try:
        dist_info_dirs = [
            d
            for d in os.listdir(site_packages)
            if d.lower().startswith("rvc_python-") and d.endswith(".dist-info")
        ]
        if not dist_info_dirs:
            raise FileNotFoundError("dist-info для rvc_python не найден после установки")
        metadata_path = os.path.join(site_packages, sorted(dist_info_dirs)[-1], "METADATA")
        with open(metadata_path, "r", encoding="utf-8") as f:
            metadata_text = f.read()
        for line in metadata_text.splitlines():
            m = re.match(r"^Requires-Dist:\s*(.+)$", line.strip(), re.IGNORECASE)
            if not m:
                continue
            spec = m.group(1).strip()
            # Пропускаем опциональные extras (маркеры вида `; extra == "..."`)
            if "extra ==" in spec:
                continue
            clause = spec.split(";")[0].strip()
            pkg_name = re.split(r"[\s<>=!\[]", clause, 1)[0].strip()
            if not pkg_name:
                continue
            if pkg_name.lower() == "fairseq":
                fairseq_spec = clause
                continue  # ставится отдельно ниже — либо уже стоит через wheel, либо через --no-deps
            if pkg_name.lower() in frozen_reqs:
                # Пакет уже зафиксирован в requirements.txt (numpy, torch и т.п.) и
                # уже стоит нужной версии — вообще не включаем его в список на
                # установку, даже голым именем. Голое имя не спасает: команда
                # ниже идёт с --upgrade, и pip всё равно лезет на индекс проверять
                # версию для КАЖДОГО пакета в списке, включая уже установленные.
                # Для torch==2.11.0+cu128 это фатально — такой сборки нет на
                # обычном PyPI (она только на отдельном индексе PyTorch), и без
                # --extra-index-url pip не находит её и падает тем же
                # ResolutionImpossible, что мы уже видели на numpy. Раз пакет
                # уже стоит нужной версии — просто не трогаем его здесь.
                continue
            # Снимаем ЛЮБОЙ точный "==X.Y.Z" пин (без диапазонов вроде ">=") —
            # такие пины в METADATA rvc-python оказались стабильно старыми и
            # тянут за собой несовместимо низкие потолки numpy (сначала
            # omegaconf==2.0.6 с битыми метаданными, потом faiss-cpu==1.7.3
            # с numpy<=1.23.5) — берём последнюю совместимую версию вместо
            # жёсткого пина автора rvc-python.
            version_part = clause[len(pkg_name) :].strip()
            if re.fullmatch(r"==\s*[\w.\-+]+", version_part):
                extra_deps.append(pkg_name)
            else:
                extra_deps.append(clause)
        emit(
            f"Реальные зависимости rvc-python из METADATA: {', '.join(extra_deps) if extra_deps else '(пусто)'}"
            + (f"; fairseq: {fairseq_spec}" if fairseq_spec else "")
        )
    except Exception as meta_err:
        if _can_clear_diagnostics_cache():
            clear_diagnostics_cache()
        emit(f"❌ Не удалось прочитать зависимости rvc-python из METADATA: {meta_err}")
        raise RuntimeError(f"Не удалось прочитать зависимости rvc-python: {meta_err}")

    # Если prebuilt wheel для fairseq не встал (сеть/неподдерживаемая версия Python),
    # rvc-python молча остался бы без fairseq — ставим его явно отдельным вызовом
    # с --no-deps (используя ровно ту версию, что объявлена в METADATA rvc-python),
    # чтобы не тянуть следом omegaconf==2.0.6 с битыми метаданными.
    if fairseq_spec and not fairseq_wheel_installed:
        emit(
            f"⚠️ Prebuilt wheel для fairseq не установился — ставлю {fairseq_spec} через pip напрямую (--no-deps, без резолвинга omegaconf)..."
        )
        cmd_fairseq = [
            PYTHON_EXE,
            "-m",
            "pip",
            "install",
            fairseq_spec,
            "--target",
            site_packages,
            "--upgrade",
            "--no-deps",
        ]
        proc = subprocess.Popen(
            cmd_fairseq,
            cwd=BASE_DIR,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.PIPE,
            bufsize=0,
        )
        _read_pip_output(proc, progress_cb)
        proc.wait()
        if proc.returncode != 0:
            if _can_clear_diagnostics_cache():
                clear_diagnostics_cache()
            emit(
                f"❌ Не удалось установить {fairseq_spec}: pip завершился с кодом {proc.returncode}"
            )
            raise RuntimeError(
                f"Не удалось установить {fairseq_spec} (ни через wheel, ни через pip)"
            )
        emit(f"✅ {fairseq_spec} установлен напрямую через pip.")

    # ── Доставка зависимостей fairseq ──
    # Prebuilt wheel fairseq ставится через --no-deps, поэтому его реальные
    # зависимости (hydra-core, bitarray, sacrebleu, ...) не попадают в
    # окружение, и при импорте rvc_python (который тянет fairseq) получаем
    # «No module named 'hydra'». Доставляем их отдельным вызовом, читая
    # Requires-Dist из METADATA самого fairseq. omegaconf исключаем — его
    # держит динамический constraint на уже стоящую версию (2.3.1), чтобы не
    # подхватить битый omegaconf==2.0.6.
    #
    # ВАЖНО: fairseq (и sacrebleu) объявляют зависимость dataclasses — это
    # бэкпорт ТОЛЬКО для Python <3.7; на 3.11 dataclasses уже в stdlib, а
    # установка бэкпорта ТЕНЕВЫМ образом перекрывает стандартный модуль и
    # ломает сам pip (AttributeError: module 'typing' has no attribute
    # '_ClassVar'). Поэтому dataclasses НИКОГДА не ставим, а sacrebleu
    # ставим отдельно с --no-deps (его реальные зависимости regex/tabulate/
    # colorama уже есть в базовом окружении и dataclasses не требуют).
    try:
        fairseq_reqs = _read_requires_dist("fairseq", site_packages)
    except Exception:
        fairseq_reqs = []
    sacrebleu_needed = False
    core_fairseq_deps = []
    for clause in fairseq_reqs:
        pkg_name = re.split(r"[\s<>=!\[]", clause, 1)[0].strip()
        low = pkg_name.lower()
        if low in ("omegaconf", "fairseq", "dataclasses"):
            continue
        if low == "sacrebleu":
            sacrebleu_needed = True
            continue
        if low in frozen_reqs:
            continue
        version_part = clause[len(pkg_name) :].strip()
        if re.fullmatch(r"==\s*[\w.\-+]+", version_part):
            core_fairseq_deps.append(pkg_name)
        else:
            core_fairseq_deps.append(clause)

    def _install_fairseq_chunk(specs):
        cmd = [
            PYTHON_EXE,
            "-m",
            "pip",
            "install",
            *specs,
            "--target",
            site_packages,
            "--upgrade",
        ]
        torch_build, torch_index = detect_torch_build(site_packages)
        if torch_index:
            cmd.extend(["--extra-index-url", torch_index])
        constraints_path = os.path.join(PORTABLE_TEMP_DIR, "rvc_constraints.txt")
        constraint_lines = _build_rvc_constraints(frozen_reqs, site_packages)
        with open(constraints_path, "w", encoding="utf-8") as f:
            f.write("\n".join(constraint_lines) + "\n")
        cmd.extend(["--constraint", constraints_path])
        emit(f"Команда установки зависимостей fairseq: {' '.join(cmd)}")
        rc, _ = _run_pip_capture(cmd, env, progress_cb)
        return rc

    if core_fairseq_deps:
        emit(
            f"Доставляю зависимости fairseq: {', '.join(core_fairseq_deps)} (нужны для импорта RVC)..."
        )
        rc = _install_fairseq_chunk(core_fairseq_deps)
        if rc != 0:
            emit("⚠️ Не удалось доставить зависимости fairseq — импорт RVC может не пройти.")
    else:
        emit("Зависимости fairseq (ядро) уже на месте (или fairseq не установлен — пропускаю).")

    if sacrebleu_needed:
        emit("Доставляю sacrebleu (--no-deps, без dataclasses-бэкпорта) + его зависимости...")
        # sacrebleu с --no-deps, чтобы не подхватить dataclasses-бэкпорт
        _install_fairseq_chunk(["sacrebleu", "--no-deps"])
        # Доставляем реальные зависимости sacrebleu, читая их прямо из
        # METADATA самого sacrebleu (исключая dataclasses-бэкпорт, который
        # ломает stdlib на Python 3.11). Раньше здесь были захардкожены
        # только regex/tabulate/colorama, из-за чего не хватало реальных
        # зависимостей (прежде всего portalocker) — и импорт rvc_python
        # (через fairseq→sacrebleu) падал с «No module named 'portalocker'».
        try:
            sacrebleu_reqs = _read_requires_dist("sacrebleu", site_packages)
        except Exception:
            sacrebleu_reqs = []
        sacrebleu_deps = []
        for clause in sacrebleu_reqs:
            pkg_name = re.split(r"[\s<>=!\[\]]", clause, 1)[0].strip()
            low = pkg_name.lower()
            if low in ("dataclasses",):
                continue
            if low in frozen_reqs:
                continue
            version_part = clause[len(pkg_name) :].strip()
            if re.fullmatch(r"==\s*[\w\.\-+]+", version_part):
                sacrebleu_deps.append(pkg_name)
            else:
                sacrebleu_deps.append(clause)
        if sacrebleu_deps:
            emit(f"Зависимости sacrebleu из METADATA: {', '.join(sacrebleu_deps)}")
            _install_fairseq_chunk(sacrebleu_deps)
        else:
            # Запасной вариант, если METADATA sacrebleu не прочитался:
            # ставим минимально известный набор, включая portalocker.
            emit(
                "⚠️ Не удалось прочитать METADATA sacrebleu — ставлю запасной набор зависимостей (regex/tabulate/colorama/portalocker)."
            )
            _install_fairseq_chunk(["regex", "tabulate", "colorama", "portalocker"])

    if extra_deps:
        requirements_path = os.path.join(BASE_DIR, "requirements.txt")
        deps_file_path = os.path.join(PORTABLE_TEMP_DIR, "rvc_extra_deps.txt")
        os.makedirs(PORTABLE_TEMP_DIR, exist_ok=True)
        with open(deps_file_path, "w", encoding="utf-8") as f:
            f.write("\n".join(extra_deps) + "\n")

        cmd_deps = [
            PYTHON_EXE,
            "-m",
            "pip",
            "install",
            "-r",
            deps_file_path,
            "--target",
            site_packages,
            "--upgrade",
            # Без --no-cache-dir: при повторных попытках уже скачанные
            # av/faiss-cpu/torchcrepe и т.п. возьмутся из PIP_CACHE_DIR.
        ]
        # Адаптивный выбор сборки torch (detect_torch_build переиспользует
        # ЕДИНУЮ логику engine.env_core.torch_setup — тот же механизм, что у
        # базовой установки torch): берём ту сборку, что уже стоит в
        # окружении, либо авто-детектим CUDA, если torch ещё не установлен.
        # Соответствующий --extra-index-url (cu128 или cpu) подставляется
        # всегда и согласован с базовой установкой, чтобы RVC-путь и
        # первичная установка резолвили одну и ту же сборку без ручного
        # переключения.
        torch_build, torch_index = detect_torch_build(site_packages)
        if torch_index:
            cmd_deps.extend(["--extra-index-url", torch_index])
        # Динамический constraint вместо статического requirements.txt:
        # пиним зафиксированные пакеты к РЕАЛЬНО установленным версиям
        # (с учётом варианта сборки +cu128/+cpu). requirements.txt теперь
        # нейтральный (torch==2.11.0 без суффикса), а реальный вариант
        # выбирается кодом — поэтому уже стоящий torch считается
        # удовлетворённым и больше не перетягивается (не будет 2.7 ГБ).
        constraints_path = os.path.join(PORTABLE_TEMP_DIR, "rvc_constraints.txt")
        constraint_lines = _build_rvc_constraints(frozen_reqs, site_packages)
        with open(constraints_path, "w", encoding="utf-8") as f:
            f.write("\n".join(constraint_lines) + "\n")
        emit(
            f"Динамический constraint для зависимостей RVC (по установленным версиям): "
            f"torch→{next((l for l in constraint_lines if l.lower().startswith('torch==')), 'n/a')}; "
            f"целевая сборка torch: {torch_build}"
        )
        cmd_deps.extend(["--constraint", constraints_path])
        emit(f"Команда установки зависимостей RVC: {' '.join(cmd_deps)}")

        # Ошибка установки прерывает транзакцию; повтор без --upgrade небезопасен.
        rc, _ = _run_pip_capture(cmd_deps, env, progress_cb)
        if rc != 0:
            if _can_clear_diagnostics_cache():
                clear_diagnostics_cache()
            emit(f"❌ Ошибка при установке зависимостей rvc-python: pip завершился с кодом {rc}")
            raise RuntimeError(f"pip завершился с кодом {rc} при установке зависимостей rvc-python")

    # ── Восстановление PyYAML (модуль yaml) ──
    # rvc-python (и всё приложение) критически зависит от yaml, но PyYAML
    # может оказаться побитым/неполным (напр. отсутствует yaml/error.py) из-за
    # предыдущих --no-deps/--target установок. pip при --upgrade НЕ чинит уже
    # «удовлетворённую» по метаданным версию с битыми файлами (и динамический
    # constraint только мешает этому, пиня PyYAML к установленной версии),
    # поэтому импорт падает с "No module named 'yaml.error'". Восстанавливаем
    # принудительно (force-reinstall, без зависимостей — у PyYAML их нет),
    # чтобы гарантированно вернуть целый yaml/error.py и _yaml.
    emit("Восстанавливаю PyYAML (модуль yaml) — критично для импорта rvc-python...")
    cmd_yaml = [
        PYTHON_EXE,
        "-m",
        "pip",
        "install",
        frozen_reqs.get("pyyaml", "PyYAML"),
        "--target",
        site_packages,
        "--upgrade",
        "--force-reinstall",
        "--no-deps",
    ]
    rc_yaml, _ = _run_pip_capture(cmd_yaml, env, progress_cb)
    if rc_yaml != 0:
        emit("⚠️ Не удалось восстановить PyYAML — импорт rvc-python может не пройти.")
    else:
        emit("✅ PyYAML восстановлен.")

    # POSIX fairseq 0.12.2 uses mutable dataclass defaults rejected by
    # Python 3.11. Apply a narrowly hash-verified fix only inside this stage.
    if sys.platform != "win32" and sys.version_info[:2] == (3, 11):
        from engine.env_core.fairseq_posix_compat import patch_fairseq

        count = patch_fairseq(site_packages)
        emit(f"Проверено исправление совместимости fairseq с Python 3.11: файлов {count}.")

    # ── Проверка импорта с АВТО-ЛЕЧЕНИЕМ недостающих модулей ──
    # rvc_python тянет глубокое дерево зависимостей (fairseq → sacrebleu →
    # portalocker и т.д.). Если на каком-то уровне не хватает модуля, вместо
    # «бесконечной» ручной правки под конкретное имя — доустанавливаем
    # недостающий пакет и повторяем проверку импорта. Это закрывает случаи
    # вроде «No module named 'portalocker'» и любой другой транзитивный
    # модуль без жёсткой привязки к конкретному названию.
    _MODULE_TO_PIP = {
        "yaml": "PyYAML",
        "PIL": "Pillow",
        "cv2": "opencv-python",
        "sklearn": "scikit-learn",
        "bs4": "beautifulsoup4",
        "sacrebleu": "sacrebleu",
        "fairseq": "fairseq",
        "portalocker": "portalocker",
    }
    status = None
    max_attempts = 6
    for attempt in range(max_attempts):
        emit(f"Проверяю корректность импорта rvc-python (попытка {attempt + 1})...")
        status = rvc_status(site_packages)
        if status["installed"]:
            break
        err = status.get("error", "") or ""
        m = re.search(r"No module named '([^']+)'", err)
        if not m:
            # Ошибка импорта не связана с отсутствующим модулем —
            # дальше угадывать бессмысленно, пробрасываем как есть.
            break
        missing_mod = m.group(1).split(".")[0]
        pip_pkg = _MODULE_TO_PIP.get(missing_mod)
        if not pip_pkg:
            emit(f"⚠️ Неизвестный модуль {missing_mod}: автоматическая установка остановлена.")
            break
        pinned_spec = frozen_reqs.get(pip_pkg.lower()) or frozen_reqs.get(
            pip_pkg.lower().replace("-", "_")
        )
        if not pinned_spec or "==" not in pinned_spec:
            emit(f"⚠️ Нет зафиксированной версии {pip_pkg}; автоматическая установка остановлена.")
            break
        emit(f"⚠️ Не хватает модуля '{missing_mod}' — устанавливаю {pinned_spec}...")
        cmd_missing = [
            PYTHON_EXE,
            "-m",
            "pip",
            "install",
            pinned_spec,
            "--target",
            site_packages,
            "--upgrade",
            "--no-deps",
        ]
        torch_build, torch_index = detect_torch_build(site_packages)
        if torch_index:
            cmd_missing.extend(["--extra-index-url", torch_index])
        rc, _ = _run_pip_capture(cmd_missing, env, progress_cb)
        if rc != 0:
            emit(f"⚠️ Не удалось доустановить {pip_pkg} (rc={rc}).")
            break

    # Принудительно очищаем кэш после установки (успешной или нет) — только если нет активной установки/восстановления
    if _can_clear_diagnostics_cache():
        clear_diagnostics_cache()

    if not status or not status["installed"]:
        msg = status.get("error") if status else "импорт не прошёл без сообщения об ошибке"
        raise RuntimeError(f"Установка завершена, но импорт не удался: {msg}")

    emit("✅ Готово — rvc-python успешно установлен и работает.")
    return status


def _rvc_entries(site_packages):
    if not os.path.isdir(site_packages):
        return []
    return [
        name
        for name in os.listdir(site_packages)
        if name.lower() == "rvc_python"
        or re.fullmatch(
            r"rvc[-_]python[-_][0-9][a-z0-9_.+!-]*\.(?:dist|egg)-info",
            name,
            re.IGNORECASE,
        )
    ]


def uninstall_rvc(progress_cb=None, *, _lock_held=False) -> bool:
    from engine.install_lock import installation
    from engine.staged_install import staged_install
    from engine.install_transaction import EnvironmentTransaction

    with installation("rvc uninstall", already_held=_lock_held):
        EnvironmentTransaction(SITE_PACKAGES).recover()
        if not _rvc_entries(SITE_PACKAGES):
            return True

        def verify(target, _):
            if _rvc_entries(target):
                raise RuntimeError("Файлы RVC не удалены")

        staged_install(
            SITE_PACKAGES, lambda stage: _uninstall_rvc(progress_cb, stage), verify, progress_cb
        )
        return True


_RVC_ASSET_BACKUP = ".rvc-auxiliary-saved"


def _save_rvc_assets(site_packages):
    source = os.path.join(site_packages, "rvc_python", "base_model")
    backup = os.path.join(site_packages, _RVC_ASSET_BACKUP)
    if os.path.lexists(source):
        if os.path.lexists(backup):
            raise RuntimeError(
                f"Две копии весов RVC обнаружены; файлы сохранены. Проверьте {backup}"
            )
        os.replace(source, backup)


def _restore_rvc_assets(site_packages):
    backup = os.path.join(site_packages, _RVC_ASSET_BACKUP)
    if not os.path.lexists(backup):
        return
    destination = os.path.join(site_packages, "rvc_python", "base_model")
    if os.path.lexists(destination):
        raise RuntimeError(
            f"Не удалось восстановить веса RVC: путь занят. Файлы сохранены в {backup}"
        )
    if not os.path.isdir(os.path.dirname(destination)):
        raise RuntimeError("Пакет RVC не установлен; сохранённые веса не перенесены")
    os.replace(backup, destination)


def _uninstall_rvc(progress_cb=None, site_packages=None) -> bool:
    """Remove only RVC's own package; shared fairseq, hydra, av etc. are retained."""
    site_packages = site_packages or SITE_PACKAGES
    if not os.path.isdir(site_packages):
        return True
    _save_rvc_assets(site_packages)
    for name in _rvc_entries(site_packages):
        full = os.path.join(site_packages, name)
        if os.path.isdir(full):
            shutil.rmtree(full)
        else:
            os.remove(full)
    if progress_cb:
        progress_cb("RVC удалён из копии; общие зависимости и вспомогательные веса сохранены.")
    return True
