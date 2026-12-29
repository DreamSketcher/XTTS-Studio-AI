import contextlib
import hashlib
import importlib.util
import json
import logging
import math
import queue
import os
import subprocess
import sys
import time
import threading
import tempfile
import uuid
from typing import Optional, Dict, Any

from engine.diagnostics import emit as diagnostic_emit, enabled as diagnostics_enabled

# rvc-python/fairseq печатают много служебных INFO и print() прямо в консоль.
# Глушим их только внутри вызова RVC; собственные краткие строки [RVC] выводим
# снаружи этого контекста.
_RVC_NOISY_LOGGER_PREFIXES = ("rvc_python", "fairseq")
_RVC_NOISE_MARKERS = (
    "please install tensorboardx",
    "no supported nvidia gpu found",
    "using cpu",
    "use cpu instead",
    "overwrite preprocess",
    "is_half:",
    "loading:",
)


class _DiscardStream:
    """Незакрываемый sink: безопасен, даже если библиотека запомнит sys.stderr."""

    encoding = "utf-8"

    def write(self, text):
        return len(text or "")

    def flush(self):
        pass

    def isatty(self):
        return False


_DISCARD_STREAM = _DiscardStream()


def _silence_rvc_loggers():
    """Оставляет WARNING/ERROR, убирая служебный INFO сторонних RVC-модулей."""
    names = set(_RVC_NOISY_LOGGER_PREFIXES)
    try:
        names.update(
            name
            for name in logging.root.manager.loggerDict
            if isinstance(name, str) and name.startswith(_RVC_NOISY_LOGGER_PREFIXES)
        )
    except Exception:
        pass
    for name in names:
        try:
            logging.getLogger(name).setLevel(logging.WARNING)
        except Exception:
            pass


@contextlib.contextmanager
def _quiet_rvc_console():
    """Подавляет только прямые print()/stderr сторонней RVC-библиотеки."""
    _silence_rvc_loggers()
    try:
        with (
            contextlib.redirect_stdout(_DISCARD_STREAM),
            contextlib.redirect_stderr(_DISCARD_STREAM),
        ):
            yield
    finally:
        # Некоторые дочерние логгеры создаются лениво при первом inference.
        _silence_rvc_loggers()


def _checkpoint_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _trust_path(model_path: str) -> str:
    return model_path + ".trust.json"


def mark_rvc_checkpoint_trusted(model_path: str, source: str = "user-confirmed") -> str:
    """Persist explicit trust bound to the exact checkpoint SHA-256."""
    if not os.path.isfile(model_path):
        raise RVCPipelineError("невозможно подтвердить отсутствующую RVC-модель")
    digest = _checkpoint_sha256(model_path)
    record = {
        "schema": 1,
        "sha256": digest,
        "source": str(source or "user-confirmed"),
        "confirmed_at": int(time.time()),
    }
    destination = _trust_path(model_path)
    temporary = destination + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as output:
            json.dump(record, output, ensure_ascii=False, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
    except Exception:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    return digest


def is_rvc_checkpoint_trusted(model_path: str) -> bool:
    """Trust is invalidated whenever checkpoint bytes change."""
    try:
        with open(_trust_path(model_path), "r", encoding="utf-8") as source:
            record = json.load(source)
        expected = str(record.get("sha256") or "").lower()
        return len(expected) == 64 and expected == _checkpoint_sha256(model_path).lower()
    except Exception:
        return False


def require_rvc_checkpoint_trusted(model_path: str) -> None:
    if not is_rvc_checkpoint_trusted(model_path):
        raise RVCPipelineError(
            "RVC checkpoint не подтверждён пользователем или был изменён после подтверждения"
        )


def _safe_model_paths(models_dir: str, model_name: str) -> tuple[str, str]:
    """Resolve an extension-less model name without allowing path traversal."""
    name = str(model_name or "").strip()
    if (
        not name
        or name in (".", "..")
        or "\x00" in name
        or any(char in name for char in ("/", "\\", ":"))
        or name.lower().endswith((".pth", ".index"))
    ):
        raise RVCPipelineError("некорректное имя RVC-модели")

    root = os.path.realpath(models_dir)
    model_path = os.path.realpath(os.path.join(root, f"{name}.pth"))
    index_path = os.path.realpath(os.path.join(root, f"{name}.index"))
    try:
        if os.path.commonpath([root, model_path]) != root:
            raise RVCPipelineError("путь RVC-модели выходит за пределы каталога моделей")
        if os.path.commonpath([root, index_path]) != root:
            raise RVCPipelineError("путь RVC-index выходит за пределы каталога моделей")
    except ValueError as exc:
        raise RVCPipelineError("некорректный путь RVC-модели") from exc
    return model_path, index_path


def _validate_rvc_checkpoint(model_path: str):
    """Рано распознаёт HTML/страницу ошибки, ошибочно сохранённую как .pth."""
    try:
        if os.path.getsize(model_path) <= 0:
            raise RVCPipelineError("файл модели пуст")
        with open(model_path, "rb") as f:
            head = f.read(4096).lstrip().lower()
    except RVCPipelineError:
        raise
    except Exception as e:
        raise RVCPipelineError(f"не удалось прочитать файл модели: {e}")

    if (
        head.startswith((b"<", b"&lt;", b"<!doctype", b"<?xml"))
        or b"<html" in head
        or b"<body" in head
    ):
        raise RVCPipelineError("файл модели повреждён: вместо весов .pth сохранена HTML-страница")


def _friendly_rvc_error(error: Exception) -> str:
    text = str(error).strip() or error.__class__.__name__
    low = text.lower()
    if "invalid load key" in low and ("'<'" in low or "&lt;" in low):
        return "файл модели повреждён: вместо весов .pth сохранена HTML-страница"
    return text


def _compact_cli_error(stdout: str, stderr: str) -> str:
    """Возвращает только последние полезные строки CLI без известного INFO-мусора."""
    useful = []
    for line in f"{stdout or ''}\n{stderr or ''}".splitlines():
        clean = line.strip()
        if not clean:
            continue
        low = clean.lower()
        if any(marker in low for marker in _RVC_NOISE_MARKERS):
            continue
        useful.append(clean)
    if not useful:
        return "подробности отсутствуют"
    return " | ".join(useful[-3:])[-800:]


class RVCPipelineError(Exception):
    """Exception class for RVC Pipeline errors."""

    pass


class RVCSelectionError(RVCPipelineError):
    """Invalid or missing RVC selection, before any synthesis has started."""

    def __init__(self, reason: str, model_path: str = ""):
        self.reason = reason
        self.model_path = model_path
        if reason == "missing":
            message = (
                f"RVC-модель не найдена: {model_path}. "
                "Выберите установленную модель в настройках качества или отключите RVC."
            )
        else:
            message = (
                "RVC включён, но модель не выбрана или имя модели некорректно. "
                "Выберите установленную модель в настройках качества или отключите RVC."
            )
        super().__init__(message)


def validate_rvc_selection(params, models_dir: str) -> None:
    """Cheap preflight only: the inference path still checks trust and file content.

    Do not implicitly turn off RVC: that would silently change the output voice.
    """
    params = params or {}
    name = str(params.get("rvc_model") or "").strip()
    if diagnostics_enabled():
        diagnostic_emit(
            "RVC preflight",
            f"enabled={bool(params.get('rvc_enable', False))}; model={name!r}; "
            f"models_dir={os.path.abspath(models_dir)!r}; cwd={os.getcwd()!r}; "
            f"pipeline={os.path.abspath(__file__)!r}; trace_version=1; "
            f"dir_exists={os.path.isdir(models_dir)}",
        )
    if not params.get("rvc_enable", False):
        return
    if not name or name == "Не выбрана":
        raise RVCSelectionError("selection")
    try:
        model_path, _ = _safe_model_paths(models_dir, name)
    except RVCPipelineError as exc:
        raise RVCSelectionError("selection") from exc
    exists = os.path.isfile(model_path)
    diagnostic_emit(
        "RVC model lookup",
        f"path={model_path!r}; file_exists={exists}; trust_record={os.path.isfile(model_path + '.trust.json')}",
    )
    if not exists:
        raise RVCSelectionError("missing", model_path)


class RVCDependencyError(RVCPipelineError):
    """Optional RVC runtime is not available to the running interpreter."""


def validate_rvc_runtime(params) -> None:
    """Cheap module-presence check; actual inference still verifies all imports."""
    if not (params or {}).get("rvc_enable", False):
        return
    from engine import rvc_environment

    if rvc_environment.mode() == "isolated" and not rvc_environment.is_worker():
        target = rvc_environment.RVC_SITE / "rvc_python" / "infer.py"
        if not target.is_file():
            raise RVCDependencyError(
                "Отдельное окружение RVC не установлено. Выберите установку в настройках окружения."
            )
        return
    try:
        spec = importlib.util.find_spec("rvc_python")
    except (ImportError, ValueError, AttributeError) as exc:
        raise RVCDependencyError(
            "Не удалось проверить библиотеку rvc-python. Откройте настройки окружения и восстановите RVC."
        ) from exc
    diagnostic_emit("RVC runtime lookup", f"python={sys.executable!r}; found={spec is not None}")
    if spec is None:
        raise RVCDependencyError(
            "Библиотека rvc-python не установлена в окружении приложения. "
            "Установите RVC или отключите RVC-постобработку в настройках качества."
        )


class RVCNotAvailableError(Exception):
    """TASK-006: RVC-окружение недоступно (нет CLI-скрипта / нет bundled Python).

    Отдельный класс от RVCPipelineError: это условие «компонент отсутствует», а не
    ошибка выполнения конвейера — вызывающий код может реагировать иначе (предложить
    установить RVC, а не показывать traceback конвертации).
    """

    pass


_RVC_CONSTRUCTION_LOCK = threading.Lock()


def _honor_cpu_device(engine, device):
    """rvc-python 0.1.5 auto-selects CUDA/MPS even when CPU was requested.

    Config is an upstream singleton: copy it before changing the current engine
    so a CPU request does not mutate another engine's configuration.
    """
    if not str(device).lower().startswith("cpu"):
        return
    config = getattr(engine, "config", None)
    vc = getattr(engine, "vc", None)
    if config is None or vc is None:
        return
    import copy

    config = copy.copy(config)
    config.device = "cpu"
    config.instead = "cpu"
    config.is_half = False
    config.use_jit = False
    config.x_pad, config.x_query, config.x_center, config.x_max = 1, 6, 38, 41
    engine.config = vc.config = config
    engine.device = "cpu"


def _create_verified_rvc_engine(infer_module, device, *, asset_progress=None):
    """Override the upstream implicit downloader only during construction.

    rvc-python 0.1.5 calls the module-level hook with its package directory.
    Missing or changed bytes fail closed; inference never starts a network fetch.
    """
    from engine import rvc_assets

    from engine import rvc_environment

    directory = rvc_assets.package_dir().resolve()
    package = directory
    if rvc_environment.is_worker():
        package = (rvc_environment.RVC_SITE / "rvc_python").resolve()
        if os.path.realpath(infer_module.__file__) != str(package / "infer.py"):
            raise RuntimeError("RVC загружен вне отдельного окружения")
    if not hasattr(infer_module, "download_rvc_models"):
        raise RuntimeError("Несовместимая версия rvc-python: отсутствует проверяемый загрузчик")
    with _RVC_CONSTRUCTION_LOCK:
        original = infer_module.download_rvc_models

        def verify_only(requested):
            if os.path.realpath(requested) != str(package):
                raise RuntimeError("Каталог вспомогательных файлов RVC неожиданно изменился")
            if asset_progress is None:
                rvc_assets.require_assets(directory)
            else:
                rvc_assets.require_assets(directory, progress_cb=asset_progress)

        infer_module.download_rvc_models = verify_only
        try:
            engine = infer_module.RVCInference(device=device)
            _honor_cpu_device(engine, device)
            if rvc_environment.is_worker():
                engine.lib_dir = str(directory)
                engine.vc.lib_dir = str(directory)
            return engine
        finally:
            infer_module.download_rvc_models = original


def _rvc_effective_device(engine):
    """Report the device actually selected by the upstream RVC config."""
    return getattr(getattr(engine, "config", None), "device", None)


def _infer_file_with_upstream_errors(engine, input_path, output_path):
    """Unmask rvc-python's swallowed vc_single errors before scipy sees a tuple."""
    vc = getattr(engine, "vc", None)
    original = getattr(vc, "vc_single", None)
    if not callable(original):
        return engine.infer_file(input_path, output_path)

    def checked(*args, **kwargs):
        result = original(*args, **kwargs)
        if isinstance(result, tuple) and result and isinstance(result[0], str):
            raise RVCPipelineError("Ошибка RVC при преобразовании:\n" + result[0][-8000:])
        return result

    vc.vc_single = checked
    try:
        return engine.infer_file(input_path, output_path)
    finally:
        vc.vc_single = original


def _run_traced_rvc_worker(cmd, *, env, cwd, trace_id, timeout=1800, heartbeat_interval=15):
    """Forward only opt-in diagnostic lines while draining both child pipes.

    Bounded tails retain error details without allowing verbose libraries to
    consume unlimited memory; timeout terminates the worker before returning.
    """
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    events = queue.Queue()

    def reader(name, stream):
        try:
            for line in stream:
                events.put((name, line))
        finally:
            stream.close()
            events.put((name, None))

    for name, stream in (("stdout", proc.stdout), ("stderr", proc.stderr)):
        threading.Thread(target=reader, args=(name, stream), daemon=True).start()
    tails = {"stdout": "", "stderr": ""}
    finished = set()
    started = time.monotonic()
    deadline = started + timeout
    next_heartbeat = started + heartbeat_interval
    diagnostic_emit("RVC worker started", f"id={trace_id}; pid={proc.pid}; timeout={timeout}s")
    try:
        while len(finished) < 2:
            now = time.monotonic()
            if now >= next_heartbeat:
                diagnostic_emit(
                    "RVC worker waiting",
                    f"id={trace_id}; pid={proc.pid}; elapsed={now - started:.1f}s; running={proc.poll() is None}",
                )
                next_heartbeat = now + heartbeat_interval
            remaining = deadline - now
            if remaining <= 0:
                raise subprocess.TimeoutExpired(cmd, timeout)
            try:
                name, line = events.get(timeout=min(0.2, remaining))
            except queue.Empty:
                continue
            if line is None:
                finished.add(name)
                continue
            tails[name] = (tails[name] + line)[-32000:]
            if name == "stdout" and line.startswith("[Диагностика "):
                diagnostic_emit("RVC worker progress", f"id={trace_id}; {line.rstrip()[:4000]}")
        proc.wait(timeout=max(0.01, deadline - time.monotonic()))
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, tails["stdout"], tails["stderr"])


def validate_rvc_advanced(protect=0.33, rms_mix_rate=0.25, filter_radius=3):
    """Validate RVC knobs consistently in the UI process and worker."""
    try:
        protect, rms_mix_rate, radius = float(protect), float(rms_mix_rate), float(filter_radius)
    except (TypeError, ValueError) as exc:
        raise RVCPipelineError("Некорректные дополнительные параметры RVC") from exc
    if not (math.isfinite(protect) and 0 <= protect <= 0.5):
        raise RVCPipelineError("RVC protect должен быть от 0 до 0.5")
    if not (math.isfinite(rms_mix_rate) and 0 <= rms_mix_rate <= 1):
        raise RVCPipelineError("RVC rms_mix_rate должен быть от 0 до 1")
    if not (math.isfinite(radius) and radius.is_integer() and 0 <= radius <= 7):
        raise RVCPipelineError("RVC filter_radius должен быть целым числом от 0 до 7")
    return protect, rms_mix_rate, int(radius)


class RVCPostProcessor:
    """
    Retrieval-based Voice Conversion (RVC) post-processor for XTTS Studio.

    This class handles the voice conversion layer, taking the raw base voice
    generated by XTTS v2 and passing it through RVC to significantly enhance
    the naturalness, timber match, emotional texture, and clarity.
    """

    def __init__(self, models_dir: str = "models/rvc", device: str = "cuda:0"):
        self.models_dir = os.path.abspath(models_dir)
        # rvc-python ожидает вид "cuda:0" / "cpu:0"; "cpu" без суффикса тоже
        # встречается в наших вызовах — нормализуем.
        self.device = self._normalize_device(device)
        os.makedirs(self.models_dir, exist_ok=True)

    @staticmethod
    def _normalize_device(device: str) -> str:
        d = (device or "cpu:0").strip().lower()
        if d in ("cpu", "cpu:0", "cpu0"):
            return "cpu:0"
        if d in ("cuda", "gpu"):
            return "cuda:0"
        if d.startswith("cuda") and ":" not in d:
            # "cuda0" → "cuda:0"
            rest = d[4:]
            return f"cuda:{rest or '0'}"
        return device

    def run_inference_via_lib(
        self,
        input_path: str,
        output_path: str,
        model_name: str,
        index_rate: float = 0.75,
        pitch_shift: int = 0,
        f0_method: str = "rmvpe",
        *,
        trace_id: str = "",
        protect: float = 0.33,
        rms_mix_rate: float = 0.25,
        filter_radius: int = 3,
    ) -> str:
        from engine import rvc_environment

        trace_id = trace_id or uuid.uuid4().hex[:12]
        started = time.monotonic()
        tracing = diagnostics_enabled()
        if tracing:
            diagnostic_emit(
                "RVC start",
                f"id={trace_id}; mode={rvc_environment.mode()}; worker={rvc_environment.is_worker()}; "
                f"python={sys.executable!r}; version={sys.version.split()[0]}; "
                f"models_dir={self.models_dir!r}; input={os.path.abspath(input_path)!r}; "
                f"input_exists={os.path.isfile(input_path)}; output={os.path.abspath(output_path)!r}; "
                f"model={model_name!r}; device={self.device!r}; f0={f0_method!r}; "
                f"pitch={pitch_shift}; index_rate={index_rate}",
            )
        try:
            protect, rms_mix_rate, filter_radius = validate_rvc_advanced(
                protect, rms_mix_rate, filter_radius
            )
            diagnostic_emit(
                "RVC advanced parameters",
                f"id={trace_id}; protect={protect}; rms_mix_rate={rms_mix_rate}; filter_radius={filter_radius}",
            )
            result = self._run_inference_via_lib(
                input_path,
                output_path,
                model_name,
                index_rate,
                pitch_shift,
                f0_method,
                trace_id=trace_id,
                tracing=tracing,
                protect=protect,
                rms_mix_rate=rms_mix_rate,
                filter_radius=filter_radius,
            )
        except Exception as error:
            diagnostic_emit(
                "RVC failed",
                f"id={trace_id}; elapsed={time.monotonic() - started:.2f}s",
                error=error,
            )
            raise
        diagnostic_emit(
            "RVC complete",
            f"id={trace_id}; elapsed={time.monotonic() - started:.2f}s; output_exists={os.path.isfile(output_path)}",
        )
        return result

    def _run_inference_via_lib(
        self,
        input_path,
        output_path,
        model_name,
        index_rate,
        pitch_shift,
        f0_method,
        *,
        trace_id,
        tracing,
        protect,
        rms_mix_rate,
        filter_radius,
    ) -> str:
        """
        Runs RVC voice conversion using rvc-python while keeping the console clean.

        В консоли остаются только выбранная модель, устройство, параметры,
        успешное завершение и одна понятная ошибка на уровне вызывающего кода.
        """
        model_path, index_path = _safe_model_paths(self.models_dir, model_name)
        diagnostic_emit(
            "RVC inference lookup",
            f"id={trace_id}; model={model_name!r}; path={model_path!r}; file_exists={os.path.isfile(model_path)}; "
            f"index_exists={os.path.isfile(index_path)}; device={self.device!r}",
        )

        if not os.path.exists(model_path):
            raise RVCPipelineError(f"модель не найдена: {model_path}")

        actual_index_path = index_path if os.path.exists(index_path) else ""
        device_label = "CPU" if self.device.lower().startswith("cpu") else self.device.upper()
        method = str(f0_method or "rmvpe")

        print(
            f"[RVC] Модель: {model_name} | устройство: {device_label} | "
            f"index: {float(index_rate):.2f} | pitch: {int(pitch_shift):+d} | f0: {method}"
        )
        diagnostic_emit("RVC checkpoint", f"id={trace_id}; checking model trust and file")
        require_rvc_checkpoint_trusted(model_path)
        _validate_rvc_checkpoint(model_path)
        diagnostic_emit(
            "RVC checkpoint",
            f"id={trace_id}; trusted=True; model_size={os.path.getsize(model_path)}; index_exists={bool(actual_index_path)}",
        )

        try:
            from engine import rvc_environment

            if rvc_environment.mode() == "isolated" and not rvc_environment.is_worker():
                output_abs = os.path.abspath(output_path)
                fd, temporary = tempfile.mkstemp(
                    prefix=".rvc-convert-", suffix=".wav", dir=os.path.dirname(output_abs)
                )
                os.close(fd)
                os.unlink(temporary)
                try:
                    cmd = rvc_environment.worker_command() + [
                        "--models-dir",
                        os.path.abspath(self.models_dir),
                        "--model",
                        model_name,
                        "--input",
                        os.path.abspath(input_path),
                        "--output",
                        temporary,
                        "--device",
                        self.device,
                        "--pitch",
                        str(int(pitch_shift)),
                        "--method",
                        method,
                        "--index-rate",
                        str(float(index_rate)),
                        "--protect",
                        str(protect),
                        "--rms-mix-rate",
                        str(rms_mix_rate),
                        "--filter-radius",
                        str(filter_radius),
                    ]
                    env = rvc_environment.worker_env()
                    if tracing:
                        cmd += ["--trace-id", trace_id]
                        diagnostic_emit(
                            "RVC worker launching",
                            f"id={trace_id}; executable={cmd[0]!r}; site={str(rvc_environment.RVC_SITE)!r}; assets={str(rvc_environment.RVC_ASSETS)!r}",
                        )
                        result = _run_traced_rvc_worker(
                            cmd, cwd=rvc_environment.BASE_DIR, env=env, trace_id=trace_id
                        )
                        diagnostic_emit(
                            "RVC worker exit",
                            f"id={trace_id}; code={result.returncode}; stdout_tail={result.stdout[-8000:]!r}; stderr_tail={result.stderr[-12000:]!r}",
                        )
                    else:
                        result = subprocess.run(
                            cmd,
                            cwd=rvc_environment.BASE_DIR,
                            env=env,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            timeout=1800,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                    if result.returncode:
                        raise RVCPipelineError(
                            "Отдельный RVC завершился с ошибкой: "
                            + _compact_cli_error(result.stdout, result.stderr)
                        )
                    if not os.path.isfile(temporary) or os.path.getsize(temporary) == 0:
                        raise RVCPipelineError("Отдельный RVC не создал выходной WAV")
                    os.replace(temporary, output_abs)
                finally:
                    if os.path.exists(temporary):
                        os.remove(temporary)
                print(f"[RVC] Конвертация завершена: {os.path.basename(output_path)}")
                return output_path
            # Импорт ленивый и тоже находится в quiet-контексте: именно здесь
            # fairseq/rvc-python обычно печатают tensorboardX, CPU и is_half.
            diagnostic_emit("RVC import", f"id={trace_id}; starting")
            with _quiet_rvc_console():
                try:
                    from rvc_python import infer as rvc_infer
                except ImportError as e:
                    raise RVCPipelineError(
                        f"библиотека rvc-python или её зависимость недоступна: {e}. "
                        "Восстановите RVC в настройках окружения."
                    ) from e
            diagnostic_emit(
                "RVC import", f"id={trace_id}; module={getattr(rvc_infer, '__file__', None)!r}; ok"
            )
            if tracing:
                for name in (
                    "numpy",
                    "torch",
                    "torchaudio",
                    "fairseq",
                    "librosa",
                    "soundfile",
                    "scipy",
                ):
                    module = sys.modules.get(name)
                    if module is not None:
                        diagnostic_emit(
                            "RVC dependency",
                            f"id={trace_id}; name={name}; version={getattr(module, '__version__', None)!r}; file={getattr(module, '__file__', None)!r}",
                        )
                torch = sys.modules.get("torch")
                if torch is not None:
                    diagnostic_emit(
                        "RVC torch build",
                        f"id={trace_id}; cuda_build={getattr(getattr(torch, 'version', None), 'cuda', None)!r}; requested_device={self.device!r}",
                    )
            diagnostic_emit(
                "RVC assets", f"id={trace_id}; checking pinned auxiliary weights and initializing"
            )
            trace_stream = sys.stdout

            def asset_progress(event):
                diagnostic_emit(
                    "RVC asset verification", f"id={trace_id}; {event}", stream=trace_stream
                )

            with _quiet_rvc_console():
                if tracing:
                    rvc_engine = _create_verified_rvc_engine(
                        rvc_infer, self.device, asset_progress=asset_progress
                    )
                else:
                    rvc_engine = _create_verified_rvc_engine(rvc_infer, self.device)
            diagnostic_emit(
                "RVC effective device",
                f"id={trace_id}; requested={self.device!r}; "
                f"effective_device={_rvc_effective_device(rvc_engine)!r}",
            )
            diagnostic_emit("RVC assets", f"id={trace_id}; verified; loading model")
            with _quiet_rvc_console():
                rvc_engine.load_model(
                    model_path,
                    version="v2",
                    index_path=actual_index_path,
                )
            diagnostic_emit("RVC model", f"id={trace_id}; loaded; converting audio")
            with _quiet_rvc_console():
                rvc_engine.set_params(
                    f0up_key=int(pitch_shift),
                    f0method=method,
                    index_rate=float(index_rate),
                    filter_radius=filter_radius,
                    resample_sr=0,
                    rms_mix_rate=rms_mix_rate,
                    protect=protect,
                )
                _infer_file_with_upstream_errors(rvc_engine, input_path, output_path)

            if not os.path.isfile(output_path):
                raise RVCPipelineError("конвертация завершилась без выходного WAV-файла")

            print(f"[RVC] Конвертация завершена: {os.path.basename(output_path)}")
            return output_path
        except RVCPipelineError:
            raise
        except TypeError as e:
            raise RVCPipelineError(
                "несовместимая версия rvc-python: ожидаются set_params(...) "
                f"и infer_file(input_path, output_path); {_friendly_rvc_error(e)}"
            ) from e
        except Exception as e:
            raise RVCPipelineError(_friendly_rvc_error(e)) from e

    def run_inference_via_cli(
        self,
        input_path: str,
        output_path: str,
        model_name: str,
        pitch_shift: int = 0,
        f0_method: str = "rmvpe",
        index_rate: float = 0.75,
        rvc_cli_dir: str = "tools/RVC_CLI",
    ) -> str:
        """
        Runs RVC conversion via a CLI subprocess call.
        Ideal for standalone executable environments or pre-built RVC packages.
        """
        model_path, index_path = _safe_model_paths(self.models_dir, model_name)
        diagnostic_emit(
            "RVC inference lookup",
            f"model={model_name!r}; path={model_path!r}; file_exists={os.path.isfile(model_path)}; "
            f"index_exists={os.path.isfile(index_path)}; device={self.device!r}",
        )

        if not os.path.exists(model_path):
            raise RVCPipelineError(f"модель не найдена: {model_path}")
        require_rvc_checkpoint_trusted(model_path)
        _validate_rvc_checkpoint(model_path)
        print(
            f"[RVC] Модель: {model_name} | CLI | index: {float(index_rate):.2f} | "
            f"pitch: {int(pitch_shift):+d} | f0: {f0_method or 'rmvpe'}"
        )

        # TASK-006: никакого PATH-fallback («rvc», «python») — только абсолютный путь
        # к bundled Python (PYTHON_EXE из engine.env_core) и обязательный CLI-скрипт.
        cli_script = os.path.join(rvc_cli_dir, "rvc.py")
        if not os.path.exists(cli_script):
            raise RVCNotAvailableError(
                "RVC CLI не найден: отсутствует tools/RVC_CLI/rvc.py. "
                "Установите/восстановите RVC-окружение."
            )

        try:
            from engine import env_core

            python_exe = getattr(env_core, "PYTHON_EXE", None) or sys.executable
        except Exception:
            python_exe = sys.executable

        cmd = [
            os.path.abspath(python_exe),
            os.path.abspath(cli_script),
            "infer",
            "--input_path",
            input_path,
            "--output_path",
            output_path,
            "--pth_path",
            model_path,
            "--f0up_key",
            str(pitch_shift),
            "--f0method",
            f0_method,
            "--index_rate",
            str(index_rate),
        ]

        if os.path.exists(index_path):
            cmd.extend(["--index_path", index_path])

        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True, encoding="utf-8")
            if not os.path.isfile(output_path):
                raise RVCPipelineError("CLI завершился без выходного WAV-файла")
            print(f"[RVC] Конвертация завершена: {os.path.basename(output_path)}")
            return output_path
        except subprocess.CalledProcessError as e:
            details = _compact_cli_error(e.stdout, e.stderr)
            raise RVCPipelineError(f"CLI завершился с кодом {e.returncode}: {details}") from e
        except RVCPipelineError:
            raise
        except FileNotFoundError as e:
            # bundled Python отсутствует — это «компонент недоступен», а не ошибка RVC
            raise RVCNotAvailableError(f"не удалось запустить bundled Python: {e}") from e
        except Exception as e:
            raise RVCPipelineError(f"не удалось запустить RVC CLI: {e}") from e


class XTTSWithRVCPipeline:
    """
    A unified orchestration class that chains XTTS v2 generation with RVC voice conversion.
    """

    def __init__(self, rvc_processor: RVCPostProcessor):
        self.rvc_processor = rvc_processor

    def generate_and_enhance(
        self,
        text: str,
        language: str,
        speaker_wav: str,
        output_path: str,
        xtts_generator_func,  # callback to generate intermediate audio using XTTS
        rvc_model: Optional[str] = None,
        rvc_settings: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Executes the dual-layer pipeline:
        1. Generates pristine base audio using XTTS v2.
        2. Post-processes the audio using RVC to enhance realism and similarity.
        """
        # If RVC model is not requested, return raw XTTS audio
        if not rvc_model:
            return xtts_generator_func(text, language, speaker_wav, output_path)

        # 1. Create a temporary path for the raw XTTS generation
        base_dir, ext = os.path.splitext(output_path)
        temp_xtts_output = f"{base_dir}_temp_xtts.wav"

        try:
            xtts_generator_func(text, language, speaker_wav, temp_xtts_output)

            if not os.path.exists(temp_xtts_output):
                raise RVCPipelineError("XTTS base generation failed to produce output file.")

            # 2. Apply RVC Voice Conversion
            # Default settings
            settings = {"index_rate": 0.75, "pitch_shift": 0, "f0_method": "rmvpe"}
            if rvc_settings:
                settings.update(rvc_settings)

            # Convert
            self.rvc_processor.run_inference_via_lib(
                input_path=temp_xtts_output,
                output_path=output_path,
                model_name=rvc_model,
                index_rate=settings["index_rate"],
                pitch_shift=settings["pitch_shift"],
                f0_method=settings["f0_method"],
            )

            return output_path

        finally:
            # Clean up intermediate file
            if os.path.exists(temp_xtts_output):
                try:
                    os.remove(temp_xtts_output)
                except Exception:
                    pass
