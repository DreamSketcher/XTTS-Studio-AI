"""Build an isolated RVC package stack in a fresh stage, without copying XTTS."""

import json
import os
import subprocess
import sys
from pathlib import Path

from engine import rvc_environment
from engine.cancellable_process import ProcessTreeStopError, run_cancellable
from engine.install_lock import installation
from engine.install_transaction import EnvironmentTransaction
from engine.staged_install import staged_install

# Only RVC's runtime and model-processing packages, not the full XTTS stack.
_SEED_PACKAGES = (
    # Linux pyworld imports pkg_resources even under isolated -S startup.
    "setuptools",
    "numpy",
    "scipy",
    "librosa",
    "soundfile",
    "av",
    "faiss-cpu",
    "pyyaml",
    "omegaconf",
    "hydra-core",
    "fastapi",
    "pydantic",
    "requests",
    "ffmpeg-python",
    "praat-parselmouth",
    "pyworld",
    "numba",
    "llvmlite",
)


def _seed(stage, variant):
    from engine.env_core import rvc_setup
    from engine.env_core.diagnostics import parse_requirements_txt
    from engine.env_core.torch_setup import _TORCH_INDEX_URLS

    frozen = parse_requirements_txt()
    missing = [name for name in _SEED_PACKAGES if name not in frozen]
    if missing:
        raise RuntimeError("Нет закреплённых RVC зависимостей: " + ", ".join(missing))
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PIP_")}
    env.update(
        PYTHONUNBUFFERED="1",
        PYTHONNOUSERSITE="1",
        PIP_CONFIG_FILE=os.devnull,
        PYTHONPATH=str(stage),
        PIP_CACHE_DIR=rvc_setup.PORTABLE_CACHE_DIR,
    )

    def emit(line):
        print(line, flush=True)

    def pip(args):
        rc, output = rvc_setup._run_pip_capture(
            [sys.executable, "-m", "pip", "install", *args, "--target", str(stage), "--upgrade"],
            env,
            emit,
        )
        if rc:
            start = output.find("The conflict is caused by:")
            detail = output[start : start + 1600] if start >= 0 else output[-1600:]
            detail = " ".join(detail.split())
            raise RuntimeError(f"Установка зависимостей RVC завершилась с кодом {rc}: {detail}")

    if variant not in _TORCH_INDEX_URLS:
        raise RuntimeError(f"Нет поддерживаемой сборки PyTorch для RVC: {variant}")
    emit(f"Устанавливаю PyTorch для отдельного RVC ({variant}); основной XTTS не изменяется.")
    pip(
        [
            "torch==2.2.2",
            "torchaudio==2.2.2",
            "torchvision==0.17.2",
            frozen["numpy"],
            "--index-url",
            _TORCH_INDEX_URLS[variant],
            "--extra-index-url",
            "https://pypi.org/simple",
        ]
    )
    constraints = Path(rvc_setup.PORTABLE_TEMP_DIR) / "rvc_isolated_constraints.txt"
    constraints.parent.mkdir(parents=True, exist_ok=True)
    constraints.write_text(
        "\n".join(rvc_setup._build_rvc_constraints(frozen, str(stage))) + "\n", encoding="utf-8"
    )
    emit("Устанавливаю библиотеки аудио и обработки RVC в отдельное окружение.")
    pip(
        [
            *(frozen[name] for name in _SEED_PACKAGES),
            # fairseq wheel is deliberately installed with --no-deps by the
            # shared safe installer; supply its runtime dependencies here.
            "bitarray",
            "resampy",
            "loguru",
            "python-multipart",
            "uvicorn",
            "regex",
            "sacrebleu",
            "tqdm",
            "--constraint",
            str(constraints),
        ]
    )
    # torchcrepe only needs the already installed torch/torchaudio, librosa,
    # numpy and soundfile. Avoid resolving PyTorch a second time: CPU/CUDA
    # local versions are not available from the default PyPI index.
    pip(["torchcrepe==0.0.24", "--no-deps"])
    rvc_setup._install_rvc(emit, str(stage))


def isolated_status(site=None, *, cancel_event=None, progress_cb=None):
    site = Path(site or rvc_environment.RVC_SITE)
    probe = r"""import sys,os,json,traceback
root=os.path.realpath(sys.argv[1]); sys.path.insert(0,root)
try:
 import numpy, torch, torchaudio, fairseq, rvc_python.infer, soundfile, scipy, av, librosa
 for mod in (numpy, torch, torchaudio, fairseq, rvc_python.infer, soundfile, scipy, av, librosa):
  if os.path.commonpath([root,os.path.realpath(mod.__file__)]) != root:
   raise RuntimeError(mod.__name__ + ' загружен не из отдельного окружения: ' + str(mod.__file__))
 print('RVC_ISOLATED_OK')
except Exception as e:
 traceback.print_exc(file=sys.stdout)
 print('RVC_ISOLATED_FAIL='+str(e)); sys.exit(1)
"""
    cmd = [
        sys.executable,
        "-I",
        "-S",
        "-u",
        "-c",
        rvc_environment.ISOLATION_BOOTSTRAP + probe,
        str(site),
    ]
    if cancel_event:
        lines = []
        try:
            run_cancellable(
                cmd,
                cwd=rvc_environment.BASE_DIR,
                env=rvc_environment.worker_env(),
                cancel_event=cancel_event,
                progress_cb=lines.append,
            )
        except (InterruptedError, ProcessTreeStopError):
            raise
        except Exception as exc:
            return {"installed": False, "error": str(exc)}
        return {"installed": "RVC_ISOLATED_OK" in lines, "error": "\n".join(lines[-4:])}
    try:
        result = subprocess.run(
            cmd,
            cwd=rvc_environment.BASE_DIR,
            env=rvc_environment.worker_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        return {
            "installed": result.returncode == 0 and "RVC_ISOLATED_OK" in result.stdout.splitlines(),
            "error": (result.stderr or result.stdout)[-2000:],
        }
    except Exception as exc:
        return {"installed": False, "error": str(exc)}


def install_isolated(progress_cb=None, *, cancel_event=None, force_repair=False, _lock_held=False):
    from engine.env_core.rvc_setup import _detect_installed_torch_variant, SITE_PACKAGES

    site = rvc_environment.RVC_SITE
    with installation("isolated RVC", already_held=_lock_held):
        EnvironmentTransaction(site).recover()
        if not force_repair and (site / "rvc_python").is_dir():
            status = isolated_status(site, cancel_event=cancel_event)
            if status["installed"]:
                if progress_cb:
                    progress_cb("Отдельное окружение RVC уже установлено и проверено.")
                return status
        variant = _detect_installed_torch_variant(SITE_PACKAGES) or "cpu"

        def build(stage):
            script = (
                "import sys; sys.path.insert(0,sys.argv[1]); "
                "from engine.rvc_isolated_install import _seed; _seed(sys.argv[2],sys.argv[3])"
            )
            event = cancel_event or __import__("threading").Event()
            run_cancellable(
                [sys.executable, "-u", "-c", script, rvc_environment.BASE_DIR, str(stage), variant],
                cwd=rvc_environment.BASE_DIR,
                env=rvc_environment.worker_env(),
                cancel_event=event,
                progress_cb=progress_cb,
            )
            return {"installed": True}

        def verify(target, result):
            status = isolated_status(target, cancel_event=cancel_event)
            if not status["installed"]:
                raise RuntimeError("Проверка отдельного RVC не прошла: " + str(status["error"]))

        try:
            return staged_install(
                site,
                build,
                verify,
                progress_cb,
                cancel_cb=cancel_event.is_set if cancel_event else None,
                copy_existing=False,
            )
        except Exception as exc:
            if (
                cancel_event
                and cancel_event.is_set()
                and not isinstance(exc, ProcessTreeStopError)
                and "Откат не выполнен" not in str(exc)
            ):
                raise InterruptedError(
                    "Установка отдельного RVC отменена; прежнее окружение сохранено"
                ) from exc
            raise
