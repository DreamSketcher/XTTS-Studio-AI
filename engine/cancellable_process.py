"""Run an installer process tree without blocking cancellation on its output pipe."""

import os
import queue
import signal
import subprocess
import threading


class ProcessTreeStopError(RuntimeError):
    """A child may still be writing; the transaction must not roll back yet."""


def _stop_tree(proc):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProcessTreeStopError(
                "Не удалось остановить процессы установки; откат не запущен. Закройте их вручную перед перезапуском."
            ) from exc
        if result.returncode and proc.poll() is None:
            raise ProcessTreeStopError(
                "Не удалось остановить процессы установки; откат не запущен. Закройте их вручную перед перезапуском."
            )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired as exc:
        raise ProcessTreeStopError(
            "Процесс установки не остановился; откат не запущен. Закройте его вручную перед перезапуском."
        ) from exc


def run_cancellable(cmd, *, cwd, env, cancel_event, progress_cb=None):
    """Cancellation stops descendants before caller attempts rollback."""
    kwargs = (
        {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    if cancel_event.is_set():
        raise InterruptedError("Установка отменена")
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        **kwargs,
    )
    lines = queue.Queue()

    def read_output():
        try:
            for line in proc.stdout:
                lines.put(line.rstrip())
        finally:
            lines.put(None)

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    tail = []
    try:
        while True:
            if cancel_event.is_set():
                _stop_tree(proc)
                raise InterruptedError("Установка отменена; выполняется откат")
            try:
                line = lines.get(timeout=0.1)
            except queue.Empty:
                if proc.poll() is not None and not reader.is_alive():
                    break
                continue
            if line is None:
                break
            tail.append(line)
            tail = tail[-20:]
            if progress_cb:
                progress_cb(line)
        code = proc.wait()
        if cancel_event.is_set():
            raise InterruptedError("Установка отменена; выполняется откат")
        if code:
            raise RuntimeError(
                "Установщик RVC завершился с кодом {}: {}".format(code, "\n".join(tail)[-3000:])
            )
    finally:
        try:
            if proc.poll() is None:
                _stop_tree(proc)
        finally:
            # A live writer can keep stdout blocked; do not wait on its pipe.
            if proc.poll() is not None:
                reader.join(timeout=5)
                if not reader.is_alive() and proc.stdout:
                    proc.stdout.close()
