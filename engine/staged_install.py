"""Run and verify an environment update in a recoverable disposable copy."""

from engine.install_transaction import EnvironmentTransaction


def staged_install(site_packages, build, verify, progress_cb=None, cancel_cb=None):
    """Caller holds the environment lock; build and both probes must raise on failure."""

    def check_cancel():
        if cancel_cb and cancel_cb():
            raise RuntimeError("Установка отменена")

    tx = EnvironmentTransaction(site_packages)
    tx.recover()
    try:
        if progress_cb:
            progress_cb("Создаю копию окружения для безопасной установки...")
        check_cancel()
        stage = tx.prepare()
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
        try:
            tx.recover()
        except Exception as rollback_exc:
            raise RuntimeError(
                f"Установка прервана: {exc}. Откат не выполнен: {rollback_exc}. "
                f"Не удаляйте журнал и резервную копию в {tx.parent}; закройте процессы и перезапустите."
            ) from exc
        raise
