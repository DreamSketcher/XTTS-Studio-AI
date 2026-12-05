# -*- coding: utf-8 -*-
"""gui.py — точка входа XTTS Studio AI.

Только запуск интерфейса: подготовка окружения, импорт GUI-модулей,
создание главного окна и mainloop(). Вся логика вынесена в engine/ (техника)
и engine/gui/ (интерфейс).
"""

import atexit
import os
import sys
import threading
import traceback

# Set before any app module can import torch. Only affects macOS, and does not
# override an explicit user-provided PyTorch setting.
from engine.mps_runtime import configure_mps_fallback

configure_mps_fallback()


def _configure_stdio():
    # A redirected Windows console can use a legacy code page. Progress and
    # tracebacks must never crash just because they contain Cyrillic/emoji.
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(errors="backslashreplace")
        except (OSError, ValueError):
            pass


_configure_stdio()
BASE_DIR = os.path.dirname(__file__)
SITE_PACKAGES = os.path.join(BASE_DIR, "python", "xtts_env", "Lib", "site-packages")
if os.path.exists(SITE_PACKAGES):
    sys.path.insert(0, SITE_PACKAGES)

# Install this before environment recovery/imports: the GUI launcher has no console.
from engine.startup_errors import report_unhandled, show_startup_error


def _global_exception_handler(exc_type, exc_value, exc_tb):
    report_unhandled(BASE_DIR, exc_type, exc_value, exc_tb)


sys.excepthook = _global_exception_handler

# ── ЗАЩИТА ОТ ЗАПУСКА ВТОРОГО ЭКЗЕМПЛЯРА (Single Instance Lock) ──
# Используем файловый лок в %TEMP%/XTTS Studio.lock для кроссплатформенности.
# На Windows также пытаемся создать named mutex для надёжности.
_single_instance_lock = None
_single_instance_lock_file = None


def _acquire_single_instance_lock() -> bool:
    """Пытается захватить лок единственного экземпляра.

    Возвращает True если лок получен, False если другой экземпляр уже запущен.
    """
    global _single_instance_lock, _single_instance_lock_file

    # Пробуем named mutex на Windows (самый надёжный способ)
    if sys.platform == "win32":
        try:
            import ctypes

            # Создаем именованный мьютекс. Если он уже существует — другой процесс держит его.
            mutex_name = "Global\\XTTS_Studio_Single_Instance_Mutex"
            kernel32 = ctypes.windll.kernel32
            mutex = kernel32.CreateMutexW(None, False, mutex_name)
            last_error = kernel32.GetLastError()
            ERROR_ALREADY_EXISTS = 183
            if last_error == ERROR_ALREADY_EXISTS:
                # Мьютекс уже существует — другой экземпляр запущен
                if mutex:
                    kernel32.CloseHandle(mutex)
                return False
            # Мьютекс создан успешно, сохраняем хендл для закрытия при выходе
            _single_instance_lock = mutex
            atexit.register(
                lambda: (
                    kernel32.CloseHandle(_single_instance_lock) if _single_instance_lock else None
                )
            )
            return True
        except Exception as e:
            print(
                f"[Single Instance] Windows mutex failed, falling back to file lock: {e}",
                file=sys.stderr,
            )

    # Fallback: файловый лок (работает на всех платформах)
    try:
        import tempfile

        lock_path = os.path.join(tempfile.gettempdir(), "XTTS_Studio.lock")
        _single_instance_lock_file = open(lock_path, "a+")
        # Never truncate or unlink a lock file used by other processes.
        if sys.platform == "win32":
            import msvcrt

            if os.fstat(_single_instance_lock_file.fileno()).st_size == 0:
                _single_instance_lock_file.write("0")
                _single_instance_lock_file.flush()
            _single_instance_lock_file.seek(0)
            msvcrt.locking(_single_instance_lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(_single_instance_lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

        def _release_lock():
            try:
                if _single_instance_lock_file:
                    if sys.platform == "win32":
                        import msvcrt

                        _single_instance_lock_file.seek(0)
                        msvcrt.locking(_single_instance_lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(_single_instance_lock_file.fileno(), fcntl.LOCK_UN)
                    _single_instance_lock_file.close()
            except Exception:
                pass

        atexit.register(_release_lock)
        return True
    except (IOError, OSError, BlockingIOError):
        # Не удалось захватить лок — другой экземпляр уже запущен
        try:
            if _single_instance_lock_file:
                _single_instance_lock_file.close()
        except Exception:
            pass
        _single_instance_lock_file = None
        return False
    except Exception as e:
        print(f"[Single Instance] Unexpected error acquiring lock: {e}", file=sys.stderr)
        return False


def _show_already_running_error():
    """Показывает ошибку, что приложение уже запущено."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "XTTS Studio AI — уже запущено",
            "Приложение уже запущено.\n\n"
            "Если окно не видно, проверьте область уведомлений (трей) или диспетчер задач.\n"
            "Можно также попробовать закрыть через диспетчер задач и запустить снова.",
        )
        root.destroy()
    except Exception:
        # Если GUI не доступен, печатаем в консоль
        print("ERROR: XTTS Studio AI is already running.", file=sys.stderr)


# Захватываем лок ПЕРВЫМ ДЕЛОМ, до любых других инициализаций
if not _acquire_single_instance_lock():
    _show_already_running_error()
    sys.exit(0)

# Recover an interrupted environment swap before importing application packages.
try:
    from engine.install_lock import installation
    from engine.install_transaction import EnvironmentTransaction

    with installation("startup recovery"):
        if EnvironmentTransaction(SITE_PACKAGES).recover():
            print("[Environment] Восстановлена незавершённая установка.")
        from engine.rvc_environment import RVC_SITE

        if EnvironmentTransaction(RVC_SITE).recover():
            print("[Environment] Восстановлена незавершённая установка отдельного RVC.")
        ffmpeg_bin = os.path.join(BASE_DIR, "ffmpeg", "bin")
        if EnvironmentTransaction(ffmpeg_bin).recover():
            print("[Environment] Восстановлена незавершённая установка FFmpeg.")
    if os.path.isdir(SITE_PACKAGES) and SITE_PACKAGES not in sys.path:
        sys.path.insert(0, SITE_PACKAGES)
except Exception as exc:
    print(f"[Environment] Невозможно безопасно запустить окружение: {exc}", file=sys.stderr)
    try:
        import tkinter as tk
        from tkinter import messagebox

        _root = tk.Tk()
        _root.withdraw()
        messagebox.showerror("XTTS Studio AI — окружение", str(exc), parent=_root)
        _root.destroy()
    except Exception:
        show_startup_error(str(exc), "XTTS Studio AI — окружение")
    sys.exit(1)


try:
    from engine.gui_cyrillic_checker import check_project_path

    check_project_path()
except Exception as e:
    print(f"[Cyrillic Checker] Skip path validation due to: {e}", file=sys.stderr)


# ── ХЕЛПЕР СОХРАНЕНИЯ ЛОГОВ СБОЕВ ВОССТАНОВЛЕНИЯ ──
def _log_startup_error(error_message):
    """
    Автоматически создает папку C:\\XTTS Studio\\logs\\ и записывает подробный
    traceback произошедшего сбоя восстановления/проверки при запуске.
    """
    try:
        logs_dir = os.path.join(BASE_DIR, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        log_file = os.path.join(logs_dir, "startup_recovery_error.log")
        import datetime

        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] ERROR DURING STARTUP RECOVERY:\n{error_message}\n")
            f.write("-" * 80 + "\n")
        print(f"[Core Setup] Лог ошибки успешно записан в файл: {log_file}")
    except Exception as log_err:
        print(f"[Core Setup] Не удалось записать лог в файл: {log_err}", file=sys.stderr)


OPEN_UPDATES_ON_STARTUP = False


def _with_tk_cleanup(function, *args, **kwargs):
    """Collect unreachable old interpreters only on the thread owning Tk.

    This must run both before the next worker starts and after the helper's
    frame has gone away: worker-side GC can otherwise destroy a previous Tk.
    """
    import gc

    gc.collect()
    try:
        return function(*args, **kwargs)
    finally:
        gc.collect()


def _show_startup_install_window(variant):
    return _with_tk_cleanup(_show_startup_install_window_impl, variant)


def _show_startup_recovery_window(
    broken_packages,
    initial_install=False,
    ffmpeg_install=False,
    rvc_install=False,
    rvc_repair=False,
    rvc_mode="shared",
):
    return _with_tk_cleanup(
        _show_startup_recovery_window_impl,
        broken_packages,
        initial_install,
        ffmpeg_install,
        rvc_install,
        rvc_repair,
        rvc_mode,
    )


def _run_scan_with_splash(diagnostics_fn):
    return _with_tk_cleanup(_run_scan_with_splash_impl, diagnostics_fn)


def _show_startup_install_window_impl(variant):
    """
    Отображает легковесное Tkinter окно установки PyTorch до того,
    как будут импортированы модули GUI и загружен PyTorch. Это гарантирует
    отсутствие блокировок DLL-файлов (PermissionError) со стороны работающего приложения.
    """
    import re
    import threading
    import tkinter as tk
    from tkinter import messagebox, ttk

    import i18n

    from engine import env_setup

    from engine.install_lock import INSTALL_LOCK

    _acquire_install_lock = INSTALL_LOCK.acquire
    _release_install_lock = INSTALL_LOCK.release

    def _get_current_install_type():
        return INSTALL_LOCK.kind

    # Пытаемся захватить лок установки
    if not _acquire_install_lock(f"startup_install:{variant}"):
        # Если не удалось захватить лок — другая установка уже идёт
        root_temp = tk.Tk()
        root_temp.withdraw()
        messagebox.showwarning(
            i18n.t("update_title"),
            f"Уже выполняется другая установка ({_get_current_install_type()}).\nДождитесь её завершения.",
            parent=root_temp,
        )
        root_temp.destroy()
        return

    win = tk.Tk()
    win.title(i18n.t("win_update_settings_title"))
    win.geometry("640x360")
    win.resizable(False, False)

    # Центрирование окна по центру экрана
    try:
        win.update_idletasks()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = (sw - 640) // 2
        y = (sh - 360) // 2
        win.geometry(f"640x360+{x}+{y}")
    except Exception:
        pass

    win.configure(bg="#2b2b2b")

    # Заголовок
    lbl_title = tk.Label(
        win,
        text=i18n.t("status_torch_setup", variant),
        fg="#ffffff",
        bg="#2b2b2b",
        font=("Segoe UI", 12, "bold"),
        justify="left",
    )
    lbl_title.pack(padx=20, pady=(20, 5), anchor="w")

    # Текст статуса
    lbl_status = tk.Label(
        win, text="", fg="#aaaaaa", bg="#2b2b2b", font=("Segoe UI", 10), justify="left"
    )
    lbl_status.pack(padx=20, pady=(0, 15), anchor="w")

    # Стилизация прогресс-бара
    style = ttk.Style(win)
    style.theme_use("clam")
    style.configure("TProgressbar", thickness=12, troughcolor="#333333", background="#2e7d32")
    progress = ttk.Progressbar(
        win, orient="horizontal", length=460, mode="determinate", style="TProgressbar"
    )
    progress.pack(padx=20, pady=(0, 20))

    # All Tcl/Tk operations, including scheduling, run on the GUI thread.
    from engine.gui.ui_thread_bridge import UIThreadBridge

    bridge = UIThreadBridge(win)
    bridge.begin()
    win.protocol("WM_DELETE_WINDOW", lambda: None)

    # Регэкспы для парсинга вывода pip в реальном времени
    _torch_percent_re = re.compile(r"(\d{1,3})%")
    _torch_ratio_re = re.compile(r"([\d.]+)\s*/\s*([\d.]+)\s*MB")

    def progress_cb(line):
        line_str = line.replace("\r", "").strip()
        if not line_str:
            return
        print(f"[Torch Setup Startup] {line_str}")
        bridge.post(lambda: lbl_status.config(text=line_str[:80]))
        m_pct = _torch_percent_re.search(line_str)
        m_ratio = _torch_ratio_re.search(line_str)
        if m_pct:
            pct = int(m_pct.group(1))
            bridge.post(lambda: progress.config(value=pct))
        elif m_ratio:
            cur, total = float(m_ratio.group(1)), float(m_ratio.group(2))
            if total > 0:
                pct = int((cur / total) * 100)
                bridge.post(lambda: progress.config(value=pct))

    def _install_thread():
        try:
            status = env_setup.install_torch(
                progress_cb=progress_cb, resume=True, variant=variant, _lock_held=True
            )
            bridge.post(
                lambda: messagebox.showinfo(
                    i18n.t("update_done_title"),
                    i18n.t("torch_install_success", variant),
                ),
            )
        except Exception as e:
            err = str(e)
            bridge.post(
                lambda: messagebox.showerror(
                    i18n.t("update_error_title"),
                    i18n.t("torch_install_failed", err),
                ),
            )
        finally:
            try:
                _release_install_lock()
            finally:
                bridge.post(finish)
                bridge.producer_done()

    def finish():
        worker.join()
        bridge.destroy()
        win.destroy()

    worker = threading.Thread(target=_install_thread, daemon=True)
    worker.start()
    win.mainloop()


def _destroy_progress_window(win, progress):
    """Cancel ttk's recurring Tcl timer before destroying its interpreter."""
    try:
        progress.stop()
    finally:
        win.destroy()


def _show_startup_recovery_window_impl(
    broken_packages,
    initial_install=False,
    ffmpeg_install=False,
    rvc_install=False,
    rvc_repair=False,
    rvc_mode="shared",
):
    """
    Отображает легковесное Tkinter окно автоматического восстановления
    удаленных/поврежденных библиотек (self-healing) до старта главного GUI.
    """
    import threading
    import tkinter as tk
    from tkinter import messagebox, ttk

    import i18n

    from engine import env_setup

    win = tk.Tk()
    win.title(i18n.t("btn_error_recovery"))
    win.geometry("640x360")
    win.resizable(False, False)

    try:
        win.update_idletasks()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = (sw - 640) // 2
        y = (sh - 360) // 2
        win.geometry(f"640x360+{x}+{y}")
    except Exception:
        pass

    win.configure(bg="#2b2b2b")

    lbl_title = tk.Label(
        win,
        text=(
            "⬇️ Установка RVC"
            if rvc_install
            else (
                "⬇️ Установка FFmpeg"
                if ffmpeg_install
                else (
                    "⬇️ Установка базовых зависимостей"
                    if initial_install
                    else "🛠️ Восстановление библиотек"
                )
            )
        ),
        fg="#ffffff",
        bg="#2b2b2b",
        font=("Segoe UI", 11, "bold"),
        justify="left",
    )
    lbl_title.pack(padx=20, pady=(20, 5), anchor="w")

    lbl_status = tk.Label(
        win,
        text="Восстановление: " + ", ".join(broken_packages)[:45] + "...",
        fg="#aaaaaa",
        bg="#2b2b2b",
        font=("Segoe UI", 9),
        justify="left",
    )
    lbl_status.pack(padx=20, pady=(0, 15), anchor="w")

    style = ttk.Style(win)
    style.theme_use("clam")
    style.configure("TProgressbar", thickness=12, troughcolor="#333333", background="#2e5b82")
    progress = ttk.Progressbar(
        win, orient="horizontal", length=590, mode="indeterminate", style="TProgressbar"
    )
    progress.pack(padx=20, pady=(0, 10))
    progress.start(10)
    from tkinter.scrolledtext import ScrolledText
    from engine.resumable_download import DownloadControl

    log_view = ScrolledText(win, height=6, width=72, state="disabled", bg="#1e1e1e", fg="#dddddd")
    log_view.pack(padx=20, fill="both", expand=True)
    buttons = tk.Frame(win, bg="#2b2b2b")
    buttons.pack(padx=20, pady=8, anchor="e")
    control = DownloadControl()
    rvc_cancel = threading.Event()
    state = {"paused": False, "cancelled": False, "download": False}
    outcome = {"ok": False, "reported": False, "error": None}
    pause_button = None

    if ffmpeg_install:

        def toggle_pause():
            if state["paused"]:
                state["paused"] = False
                control.resume()
                pause_button.config(text="Пауза")
            else:
                state["paused"] = True
                control.pause()
                pause_button.config(text="Продолжить")
                lbl_status.config(text="Приостановка после текущего сетевого чтения...")

        def cancel_download():
            state["cancelled"] = True
            control.cancel()
            pause_button.config(state="disabled")
            cancel_button.config(state="disabled", text="Остановка...")
            lbl_status.config(text="Останавливаем загрузку; файл будет сохранён.")

        pause_button = tk.Button(buttons, text="Пауза", command=toggle_pause, state="disabled")
        pause_button.pack(side="left", padx=5)
        cancel_button = tk.Button(buttons, text="Отмена", command=cancel_download)
        cancel_button.pack(side="left")
    elif rvc_install:

        def cancel_rvc():
            state["cancelled"] = True
            rvc_cancel.set()
            cancel_button.config(state="disabled", text="Остановка...")
            lbl_status.config(text="Останавливаем установку и восстанавливаем окружение...")

        cancel_button = tk.Button(buttons, text="Отмена", command=cancel_rvc)
        cancel_button.pack(side="left")
    else:
        tk.Label(
            buttons,
            text="Установка выполняется; текущий этап нельзя безопасно прервать.",
            bg="#2b2b2b",
            fg="#aaaaaa",
        ).pack()

    from engine.gui.ui_thread_bridge import UIThreadBridge

    bridge = UIThreadBridge(win)
    bridge.begin()

    def progress_cb(line):
        line_str = line.replace("\r", "").strip()
        if not line_str:
            return
        print(f"[Recovery Startup] {line_str}")
        try:
            log_dir = os.path.join(BASE_DIR, "logs")
            os.makedirs(log_dir, exist_ok=True)
            with open(
                os.path.join(log_dir, "recovery_pip_output.log"), "a", encoding="utf-8"
            ) as log:
                log.write(line_str + "\n")
        except OSError:
            pass
        try:

            def update_progress():
                if not state["paused"]:
                    lbl_status.config(text=line_str[:100])
                log_view.configure(state="normal")
                log_view.insert("end", line_str + "\n")
                if int(log_view.index("end-1c").split(".")[0]) > 300:
                    log_view.delete("1.0", "51.0")
                log_view.see("end")
                log_view.configure(state="disabled")
                if ffmpeg_install:
                    import re

                    match = re.match(r"FFmpeg: (\d+) / (\d+) байт(?:\s|$)", line_str)
                    state["download"] = bool(match) or line_str.startswith(
                        (
                            "Скачиваю компактные FFmpeg",
                            "Продолжаю почти завершённую загрузку",
                            "Загрузка ffmpeg",
                            "Загрузка ffprobe",
                        )
                    )
                    if match:
                        current, total = map(int, match.groups())
                        progress.stop()
                        progress.configure(mode="determinate", maximum=total, value=current)
                    else:
                        progress.configure(mode="indeterminate")
                        progress.start(10)
                    enabled = (state["download"] or state["paused"]) and not state["cancelled"]
                    pause_button.configure(state="normal" if enabled else "disabled")
                    cancel_button.configure(state="normal" if enabled else "disabled")

            bridge.post(update_progress)
        except RuntimeError:
            # Окно уже не в mainloop (например, было закрыто раньше времени
            # или сработала гонка потоков) — обновление интерфейса просто
            # пропускаем, восстановление в фоновом потоке продолжается,
            # а реальный текст ошибки pip всё равно уже записан в
            # logs/recovery_pip_output.log функцией emit() в diagnostics.py.
            pass

    # Never destroy this window while the background installer is writing.
    win.protocol("WM_DELETE_WINDOW", cancel_rvc if rvc_install else lambda: None)

    def _recovery_thread():
        lock_acquired = False
        try:
            from engine.install_lock import INSTALL_LOCK

            _acquire_install_lock = INSTALL_LOCK.acquire
            _release_install_lock = INSTALL_LOCK.release

            def _get_current_install_type():
                return INSTALL_LOCK.kind

            # Пытаемся захватить лок установки
            if not _acquire_install_lock("startup_recovery"):
                # Если не удалось захватить лок — другой процесс восстановления уже идёт
                def report_lock():
                    messagebox.showwarning(
                        i18n.t("update_title"),
                        f"Уже выполняется другая установка ({_get_current_install_type()}).\nДождитесь её завершения.",
                        parent=win,
                    )
                    outcome["reported"] = True

                bridge.post(report_lock)
                return

            lock_acquired = True

            if ffmpeg_install:
                from engine.ffmpeg_setup import install_ffmpeg

                while True:
                    try:
                        install_ffmpeg(progress_cb=progress_cb, _lock_held=True, control=control)
                        break
                    except InterruptedError:
                        return
                    except Exception as exc:
                        _log_startup_error(traceback.format_exc())
                        answer = {"retry": False}
                        ready = threading.Event()
                        error = str(exc)

                        def ask_retry():
                            try:
                                answer["retry"] = messagebox.askretrycancel(
                                    "Ошибка загрузки FFmpeg",
                                    error + "\n\nЧастичный файл сохранён. Повторить?",
                                    parent=win,
                                )
                            finally:
                                ready.set()

                        bridge.post(ask_retry)
                        ready.wait()
                        if not answer["retry"]:
                            return
                outcome["ok"] = True
                bridge.post(
                    lambda: messagebox.showinfo(
                        i18n.t("update_done_title"), "FFmpeg и ffprobe установлены и проверены."
                    ),
                )
                return

            if initial_install:
                from engine.first_run import install_first_environment

                install_first_environment(progress_cb=progress_cb, _lock_held=True)
                outcome["ok"] = True
                bridge.post(
                    lambda: messagebox.showinfo(
                        i18n.t("update_done_title"), "Базовые зависимости установлены и проверены."
                    ),
                )
                return

            if rvc_install:
                if rvc_mode == "isolated":
                    from engine.rvc_isolated_install import install_isolated as install_rvc
                else:
                    from engine.env_core.rvc_setup import install_rvc

                try:
                    install_rvc(
                        progress_cb=progress_cb,
                        _lock_held=True,
                        cancel_event=rvc_cancel,
                        force_repair=rvc_repair,
                    )
                except InterruptedError:
                    outcome["cancelled"] = True
                    return
                outcome["ok"] = True
                bridge.post(
                    lambda: messagebox.showinfo(
                        i18n.t("update_done_title"), "RVC установлен и проверен."
                    ),
                )
                return

            try:
                from engine.gui.env_settings import PACKAGE_PIP_SPEC
            except ImportError:
                PACKAGE_PIP_SPEC = {
                    "torch": "torch==2.2.2 torchaudio==2.2.2 torchvision==0.17.2",
                    "torchaudio": "torchaudio==2.2.2",
                    "torchvision": "torchvision==0.17.2",
                    "tts": "TTS==0.22.0",
                    "numpy": "numpy==1.26.4",
                    "pygame": "pygame",
                    "customtkinter": "customtkinter",
                    "num2words": "num2words",
                    "llama_cpp": "llama-cpp-python",
                    "soundfile": "soundfile",
                    "rvc_python": "rvc-python",
                    "av": "av==10.0.0",
                }

            # Записываем сломанные пакеты в кэш удалений, чтобы run_error_recovery() знал, что чинить
            cache = env_setup.load_safe_files_cache()
            # Используем общий PACKAGE_PIP_SPEC (синхронизируется с env_settings.py)
            import time

            for pkg in broken_packages:
                pip_spec = PACKAGE_PIP_SPEC.get(pkg, pkg)
                if "deleted_files" not in cache or not isinstance(cache["deleted_files"], list):
                    cache["deleted_files"] = []
                cache["deleted_files"].append(
                    {
                        "path": f"site-packages/{pkg}",
                        "size": 0,
                        "package": pip_spec,
                        "timestamp": time.time(),
                    }
                )
            env_setup.save_safe_files_cache(cache)

            # Запускаем автовосстановление
            restored = env_setup.run_error_recovery(progress_cb=progress_cb, _lock_held=True)
            if restored:
                outcome["ok"] = True
                bridge.post(
                    lambda: messagebox.showinfo(
                        i18n.t("update_done_title"),
                        "Библиотеки успешно восстановлены:\n" + ", ".join(restored),
                    ),
                )
            else:
                bridge.post(
                    lambda: messagebox.showwarning(
                        i18n.t("update_error_title"),
                        "Не удалось переустановить библиотеки. Проверьте интернет-соединение.",
                    ),
                )
        except BaseException as e:
            from engine.cancellable_process import ProcessTreeStopError

            if isinstance(e, ProcessTreeStopError):
                outcome["unsafe"] = True
            err_trace = traceback.format_exc()
            _log_startup_error(err_trace)
            outcome["error"] = f"{type(e).__name__}: {e}"

            def report_failure():
                message = (
                    f"Ошибка установки или восстановления:\n{outcome['error']}\n\n"
                    "Журналы (если папка доступна): logs/startup_recovery_error.log "
                    "и logs/recovery_pip_output.log. Проверьте интернет, место и права."
                )
                outcome["reported"] = show_startup_error(message, "XTTS Studio — ошибка установки")

            try:
                bridge.post(report_failure)
            except Exception:
                pass
        finally:
            try:
                if lock_acquired:
                    _release_install_lock()
            finally:
                bridge.post(finish)
                bridge.producer_done()

    def finish():
        # The worker and its closures must be gone before destroying Tcl.
        worker.join()
        bridge.destroy()
        _destroy_progress_window(win, progress)

    worker = threading.Thread(target=_recovery_thread, daemon=True)
    worker.start()
    win.mainloop()
    return outcome


def _run_scan_with_splash_impl(diagnostics_fn):
    """Показывает переливающийся сплэш-экран ("XTTS Studio AI"), пока в фоновом
    потоке выполняется diagnostics_fn() — САМА диагностика не меняется ни
    на йоту, это чистая визуальная обёртка поверх честного скана.

    Сознательно НЕ переиспользует движок радуги из header_panel.py (там PIL +
    неявный импорт customtkinter через env_settings/ai_status_window) — сплэш
    должен пережить даже ситуацию, когда именно customtkinter/PIL сломаны,
    ведь для обнаружения такой поломки diagnostics_fn и запускается. Поэтому
    здесь только «голый» tkinter + colorsys (тот же принцип HSV-цикла, что и
    в neon_widgets/header_panel, но без внешних зависимостей).
    """
    import colorsys
    import tkinter as tk
    import webbrowser

    GITHUB_URL = "https://github.com/DreamSketcher/XTTS-Studio-AI"
    result = {}
    worker = None
    worker_started = False
    splash = None
    closed = False
    timers = {"pulse": None, "poll": None}
    done = threading.Event()

    def _close_splash():
        nonlocal closed
        if closed or splash is None:
            return
        closed = True
        for timer in timers.values():
            if timer is not None:
                try:
                    splash.after_cancel(timer)
                except tk.TclError:
                    pass
        timers.update(pulse=None, poll=None)
        try:
            splash.destroy()
        except tk.TclError:
            pass

    try:
        splash = tk.Tk()
        splash.overrideredirect(True)
        splash.configure(bg="#0d1117")
        w, h = 360, 140
        sw = splash.winfo_screenwidth()
        sh = splash.winfo_screenheight()
        splash.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

        title_lbl = tk.Label(
            splash,
            text="XTTS Studio AI",
            font=("Segoe UI", 20, "bold"),
            bg="#0d1117",
            fg="#58a6ff",
        )
        title_lbl.pack(pady=(24, 0))

        author_lbl = tk.Label(
            splash,
            text="by EXIZ10TION",
            font=("Segoe UI", 9, "italic"),
            bg="#0d1117",
            fg="#7c6aa5",
            cursor="hand2",
        )
        author_lbl.pack(pady=(0, 2))
        # Клик по подписи автора открывает репозиторий в браузере по умолчанию
        author_lbl.bind("<Button-1>", lambda e: webbrowser.open(GITHUB_URL))

        # Жирное подчёркивание под подписью — обычный Label.underline слишком
        # тонкий и не поддаётся управлению толщиной, поэтому рисуем отдельной
        # полосой того же цвета, что и текст (ширина подгоняется под текст
        # после отрисовки).
        author_underline = tk.Frame(splash, bg="#7c6aa5", height=2, cursor="hand2")
        author_underline.pack(pady=(0, 8))
        author_underline.bind("<Button-1>", lambda e: webbrowser.open(GITHUB_URL))
        splash.update_idletasks()
        author_underline.configure(width=author_lbl.winfo_reqwidth())

        status_lbl = tk.Label(
            splash,
            text="Проверка окружения...",
            font=("Segoe UI", 10),
            bg="#0d1117",
            fg="#8b949e",
        )
        status_lbl.pack()

        hue_state = {"h": 0.0}
        # Смещение и приглушённые sat/val для подписи автора — тот же принцип,
        # что и в header_panel._author_style (title и author не должны
        # моргать абсолютно синхронно и одним и тем же цветом).
        AUTHOR_HUE_OFFSET = 0.15
        AUTHOR_SAT, AUTHOR_VAL = 0.55, 0.85

        def _pulse():
            timers["pulse"] = None
            hue_state["h"] = (hue_state["h"] + 0.012) % 1.0
            r, g, b = colorsys.hsv_to_rgb(hue_state["h"], 0.65, 1.0)
            title_color = f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"
            ah = (hue_state["h"] + AUTHOR_HUE_OFFSET) % 1.0
            ar, ag, ab = colorsys.hsv_to_rgb(ah, AUTHOR_SAT, AUTHOR_VAL)
            author_color = f"#{int(ar * 255):02x}{int(ag * 255):02x}{int(ab * 255):02x}"
            try:
                title_lbl.configure(fg=title_color)
                author_lbl.configure(fg=author_color)
                author_underline.configure(bg=author_color)
                timers["pulse"] = splash.after(40, _pulse)
            except Exception:
                pass

        _pulse()

        def _worker():
            try:
                result["value"] = diagnostics_fn()
            except Exception as e:
                result["error"] = e
            finally:
                done.set()

        def _poll_worker():
            timers["poll"] = None
            if not done.is_set():
                timers["poll"] = splash.after(20, _poll_worker)
                return
            worker.join()
            _close_splash()

        worker = threading.Thread(target=_worker, daemon=True)
        worker.start()
        worker_started = True
        timers["poll"] = splash.after(20, _poll_worker)
        splash.mainloop()
    except Exception as e:
        print(f"[Core Setup] Сплэш недоступен ({e}), скан без анимации.")
    finally:
        # Worker completion and all timer cancellation happen before Tcl dies.
        if worker_started:
            worker.join()
        _close_splash()
        # Break the recursively scheduled callbacks' closure cycles here, on
        # the Tk thread, not later in a worker's garbage collection.
        _pulse = None
        _poll_worker = None
        # A propagated diagnostic exception retains this frame in its
        # traceback. Do not let that traceback retain Tk objects.
        title_lbl = author_lbl = author_underline = status_lbl = None
        splash = None

    if not worker_started:
        return diagnostics_fn()

    if "error" in result:
        raise result["error"]
    return result.get("value")


def _startup_dependency_failure(message):
    """Report a blocked startup even when the executable hides its console."""
    _log_startup_error(message)
    print(f"[Core Setup] {message}", file=sys.stderr)
    show_startup_error(message, "XTTS Studio — зависимости")
    sys.exit(1)


def _ensure_dependencies_before_startup():
    """
    Единая система самолечения (Self-Healing) всех библиотек при старте.
    Проверяет работоспособность всех 11 пакетов. Если обнаружен критический сбой,
    предлагает запустить фоновую установку/исправление поврежденных пакетов.
    """
    global OPEN_UPDATES_ON_STARTUP
    try:
        from engine.settings_store import load_settings, save_settings

        st = load_settings()
        # Explicitly requested optional RVC installation happens before the GUI
        # imports torch/pygame DLLs, so the staged environment can be promoted.
        if st.get("install_rvc_on_startup") is True:
            st["install_rvc_on_startup"] = False
            rvc_repair = st.pop("repair_rvc_on_startup", False) is True
            rvc_mode = st.pop("install_rvc_mode", "shared")
            if rvc_mode not in ("shared", "isolated"):
                _startup_dependency_failure("Неизвестный режим окружения RVC.")
            if not save_settings(st):
                _startup_dependency_failure("Не удалось сохранить состояние установки RVC.")
            if rvc_mode == "isolated":
                rvc_result = _show_startup_recovery_window(
                    ["rvc-python"], rvc_install=True, rvc_repair=rvc_repair, rvc_mode="isolated"
                )
            elif rvc_repair:
                rvc_result = _show_startup_recovery_window(
                    ["rvc-python"], rvc_install=True, rvc_repair=True
                )
            else:
                rvc_result = _show_startup_recovery_window(["rvc-python"], rvc_install=True)
            if isinstance(rvc_result, dict) and rvc_result.get("ok"):
                settings = load_settings()
                settings["rvc_runtime_mode"] = rvc_mode
                if not save_settings(settings):
                    _startup_dependency_failure("Не удалось сохранить выбранное окружение RVC.")
            if isinstance(rvc_result, dict) and rvc_result.get("unsafe"):
                _startup_dependency_failure(
                    "Процессы установки RVC не остановились. Закройте их вручную до перезапуска; файлы восстановления сохранены."
                )
        # Если затребована безопасная переустановка после рестарта
        auto_variant = st.get("install_variant_on_startup")
        if auto_variant:
            st["install_variant_on_startup"] = None
            st["open_updates_on_startup"] = False
            save_settings(st)
            _show_startup_install_window(auto_variant)
            OPEN_UPDATES_ON_STARTUP = True
            os.environ["OPEN_UPDATES_ON_STARTUP"] = "1"
            return
        if st.get("open_updates_on_startup"):
            OPEN_UPDATES_ON_STARTUP = True
            os.environ["OPEN_UPDATES_ON_STARTUP"] = "1"
            st["open_updates_on_startup"] = False
            save_settings(st)
    except Exception as e:
        print(f"[Core Setup] Ошибка загрузки настроек автозапуска: {e}")

    if OPEN_UPDATES_ON_STARTUP:
        os.environ["OPEN_UPDATES_ON_STARTUP"] = "1"
        return

    try:
        from engine import env_setup
    except Exception as e:
        _startup_dependency_failure(f"Не удалось загрузить диагностику окружения: {e}")

    # get_broken_critical импортируем НАПРЯМУЮ из diagnostics.py, в обход
    # прокси-модуля env_setup (engine/env_core/__init__.py может явно
    # перечислять экспортируемые имена, и туда эту функцию можно забыть
    # добавить — прямой импорт работает независимо от этого списка).
    try:
        from engine.env_core.diagnostics import CRITICAL_COMPONENTS, get_broken_critical
    except Exception as e:
        _startup_dependency_failure(f"Не удалось загрузить проверку зависимостей: {e}")

    # Check before downloading gigabytes or trying to repair an existing torch.
    # Installing a system-wide redistributable is a separate, user-approved action.
    if sys.platform == "win32":
        from engine.windows_vc_runtime import OFFICIAL_URL, missing_runtime, runtime_explanation

        try:
            missing = missing_runtime(SITE_PACKAGES)
        except OSError as exc:
            _startup_dependency_failure(f"Не удалось проверить библиотеки Visual C++: {exc}")
        if missing:
            import tkinter as tk
            from tkinter import messagebox
            import webbrowser

            root_temp = tk.Tk()
            root_temp.withdraw()
            try:
                open_download = messagebox.askyesno(
                    "XTTS Studio — требуется Visual C++ Runtime",
                    runtime_explanation(missing)
                    + "\n\nОткрыть официальный сайт загрузки Microsoft?",
                    parent=root_temp,
                )
            finally:
                root_temp.destroy()
            if open_download:
                try:
                    if not webbrowser.open(OFFICIAL_URL):
                        _startup_dependency_failure(
                            "Не удалось открыть браузер. " + runtime_explanation(missing)
                        )
                except Exception:
                    _startup_dependency_failure(
                        "Не удалось открыть браузер. " + runtime_explanation(missing)
                    )
            sys.exit(1)

    # A completely empty target needs the whole pinned dependency graph, not
    # the legacy recovery path which installs individual modules with --no-deps.
    from engine.first_run import is_empty_target

    if is_empty_target(SITE_PACKAGES):
        import tkinter as tk
        from tkinter import messagebox

        root_temp = tk.Tk()
        root_temp.withdraw()
        try:
            consent = messagebox.askyesno(
                "XTTS Studio — первая установка",
                "Базовое окружение отсутствует. Скачать и установить закреплённые "
                "зависимости и CPU PyTorch из PyPI и официального индекса PyTorch?\n\n"
                "Потребуется интернет, несколько гигабайт и дополнительное место для копии. "
                "Некоторые пакеты могут собираться из исходников и запускать код сборки; их build-зависимости не закреплены хэшами. "
                "Для TTS 0.22.0 в Windows используется проверенный официальный Python-код и NumPy-вариант вместо Cython, без компилятора C++. "
                "Модель XTTS будет предложена отдельно; согласие с её лицензией обязательно.",
                parent=root_temp,
            )
        finally:
            root_temp.destroy()
        if not consent:
            sys.exit(0)
        outcome = _show_startup_recovery_window(["базовое окружение"], initial_install=True)
        # Never close silently when a worker failed before it could show an error.
        if is_empty_target(SITE_PACKAGES):
            if not isinstance(outcome, dict) or not outcome.get("reported"):
                _startup_dependency_failure(
                    "Базовое окружение не установлено. Установка прервалась или завершилась с ошибкой. "
                    "Проверьте logs/startup_recovery_error.log и logs/recovery_pip_output.log, "
                    "интернет, права на папку и свободное место; затем повторите запуск."
                )
            sys.exit(1)
        if SITE_PACKAGES not in sys.path:
            sys.path.insert(0, SITE_PACKAGES)

    print("[Core Setup] Полная диагностика системных библиотек...")
    try:
        diag_status = _run_scan_with_splash(
            lambda: env_setup.run_full_diagnostics(force_refresh=True)
        )
    except Exception as exc:
        _startup_dependency_failure(f"Сбой диагностики при запуске: {exc}")

    if (
        not isinstance(diag_status, dict)
        or "error" in diag_status
        or not CRITICAL_COMPONENTS.issubset(diag_status)
    ):
        # Записываем подробный лог ошибки при сбое диагностики
        _startup_dependency_failure(
            f"Диагностика завершилась с ошибкой или неполным результатом: {diag_status}"
        )

    # Находим ДЕЙСТВИТЕЛЬНО неисправные критичные библиотеки (те, без
    # которых невозможен вывод аудио TTS или запуск GUI). llama_cpp и
    # rvc_python — опциональные модули, их отсутствие не считается
    # поломкой (см. diagnostics.get_broken_critical / OPTIONAL_COMPONENTS).
    broken_critical = get_broken_critical(diag_status)

    if not broken_critical:
        # Если все критические импортируются — продолжаем запуск
        print("[Core Setup] Все критические библиотеки исправны. Продолжаю запуск.")
        return

    # Если критические сломаны — показываем диалог восстановления!
    print(f"[Core Setup] Обнаружены поврежденные критические библиотеки: {broken_critical}")
    try:
        import tkinter as tk
        from tkinter import messagebox

        root_temp = tk.Tk()
        root_temp.withdraw()
        title = "🛠️ Восстановление библиотек"
        msg = (
            f"Внимание: обнаружены поврежденные или отсутствующие критические библиотеки:\n"
            f"👉 {', '.join(broken_critical)}\n\n"
            f"Без них запуск приложения невозможен.\n\n"
            f"Запустить автоматическое восстановление и исправление через интернет?"
        )
        res = messagebox.askyesno(title, msg, parent=root_temp)
        if res is True:
            # Запускаем startup-окно восстановления для всех сломанных пакетов!
            root_temp.destroy()
            _show_startup_recovery_window(broken_critical)
            updated = _run_scan_with_splash(
                lambda: env_setup.run_full_diagnostics(force_refresh=True)
            )
            remaining = (
                get_broken_critical(updated) if isinstance(updated, dict) else broken_critical
            )
            if remaining:
                _startup_dependency_failure(
                    "После восстановления остались неисправные зависимости: "
                    + ", ".join(remaining)
                    + ". Подробнее: logs/recovery_pip_output.log"
                )
        else:
            print("[Core Setup] Пользователь отказался от исправления. Завершение работы.")
            root_temp.destroy()
            sys.exit(0)
    except SystemExit:
        raise
    except Exception as e:
        # Записываем подробный лог ошибки при показе диалога восстановления
        err_trace = traceback.format_exc()
        _log_startup_error(err_trace)
        _startup_dependency_failure(
            f"Ошибка восстановления зависимостей: {e}. Подробнее: logs/startup_recovery_error.log"
        )


def _ensure_coqui_tos_agreed_before_startup():
    """Проверяет CPML до импорта TTS-движка и восстановления зависимостей.

    Использует только лёгкий модуль согласия и Tk-диалог. Поломка num2words,
    pydub, torch и других ML-зависимостей больше не пропускает лицензионный
    экран. Отказ или невозможность показать/сохранить согласие не позволяет
    продолжить запуск молча (issue #4).
    """
    try:
        from engine.gui.license_consent import confirm_coqui_tos

        if confirm_coqui_tos(source="startup-dialog"):
            return
        print("[Core Setup] Пользователь не подтвердил CPML. Завершение работы.")
        sys.exit(0)
    except Exception as e:
        _log_startup_error(traceback.format_exc())
        message = (
            f"Не удалось подтвердить или сохранить согласие с CPML: {e}\n\n"
            "Проверьте доступ к графическому окружению, права на запись в json/ "
            "и logs/startup_recovery_error.log. Запуск остановлен."
        )
        print(f"[Core Setup] {message}", file=sys.stderr)
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            try:
                root.withdraw()
                messagebox.showerror("XTTS Studio — CPML", message, parent=root)
            finally:
                root.destroy()
        except Exception:
            pass
        sys.exit(1)


def _ensure_ffmpeg_before_startup():
    """Offer missing audio tools separately; declining leaves WAV available."""
    if sys.platform != "win32" or OPEN_UPDATES_ON_STARTUP:
        return
    from engine.ffmpeg_setup import TOTAL_SIZE, ffmpeg_status

    if ffmpeg_status():
        return
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    try:
        accepted = messagebox.askyesno(
            "XTTS Studio — FFmpeg",
            "FFmpeg или ffprobe отсутствуют либо не работают. Скачать и установить "
            f"закреплённую Windows GPL-сборку FFmpeg 6.1.1 (~{TOTAL_SIZE / 1_000_000:.0f} МБ) с GitHub?\n\n"
            "Если старый архив почти докачан, установка продолжит его загрузку. "
            "Она нужна для MP3 и некоторых входных форматов; файлы проверяются по SHA-256. "
            "При отказе приложение продолжит работу, но эти форматы могут быть недоступны.",
            parent=root,
        )
    finally:
        root.destroy()
    if accepted:
        _show_startup_recovery_window(["FFmpeg", "ffprobe"], ffmpeg_install=True)
        if not ffmpeg_status():
            _startup_dependency_failure(
                "FFmpeg не прошёл проверку после установки. Подробнее: logs/recovery_pip_output.log"
            )


_ensure_coqui_tos_agreed_before_startup()
_ensure_dependencies_before_startup()
_ensure_ffmpeg_before_startup()

from engine import updater
from engine.gui.main_window import create_main_window


def main():
    # ВАЖНО: проверка обновления — самое первое, что делает приложение.
    # Если прошлый запуск (после apply_update) не дошёл до
    # updater.confirm_update_success() внутри create_main_window(), значит
    # обновление сломало старт — файлы уже автоматически откачены здесь.
    startup_status = updater.check_startup_health()
    root = create_main_window(startup_status=startup_status)

    # Если был выбран переход в настройки обновлений, открываем панель
    if OPEN_UPDATES_ON_STARTUP:
        try:
            from engine.gui import env_settings

            # ...
            root.after(500, lambda: env_settings.open_env_settings_window())
        except Exception as e:
            print(f"[Torch] Ошибка автооткрытия настроек: {e}")

    root.mainloop()


if __name__ == "__main__":
    main()
