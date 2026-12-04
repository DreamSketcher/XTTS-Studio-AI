"""Run and verify an environment update in a recoverable disposable copy."""

from engine.install_transaction import EnvironmentTransaction


def staged_install(
    site_packages, build, verify, progress_cb=None, cancel_cb=None, *, copy_existing=True
):
    """Caller holds the environment lock; build and both probes must raise on failure."""

    def check_cancel():
        if cancel_cb and cancel_cb():
            raise RuntimeError("Установка отменена")

    tx = EnvironmentTransaction(site_packages)
    tx.recover()
    try:
        if progress_cb:
            progress_cb(
                "Создаю копию окружения для безопасной установки..."
                if copy_existing
                else "Подготавливаю отдельное окружение RVC без копирования основного..."
            )
        check_cancel()
        if not copy_existing:
            stage = tx.prepare(cancel_cb=cancel_cb, copy_existing=False)
        else:
            stage = tx.prepare(cancel_cb=cancel_cb) if cancel_cb else tx.prepare()
        check_cancel()
        result = build(stage)
        check_cancel()
        verify(stage, result)
        check_cancel()
        if progress_cb:
            progress_cb("Применяю проверенную копию окружения...")
        tx.promote()
        check_cancel()
        verify(site_packages, result)
        check_cancel()
        tx.commit()
        return result
    except BaseException as exc:
        from engine.cancellable_process import ProcessTreeStopError

        if isinstance(exc, ProcessTreeStopError):
            # Keep the durable journal and stage intact while a process may
            # still be writing there; it is unsafe to start recovery now.
            raise
        try:
            tx.recover()
        except Exception as rollback_exc:
            raise RuntimeError(
                f"Установка прервана: {exc}. Откат не выполнен: {rollback_exc}. "
                f"Не удаляйте журнал и резервную копию в {tx.parent}; закройте процессы и перезапустите."
            ) from exc
        raise
