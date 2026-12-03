/* Windows launcher. No network access: bootstrap_runtime.ps1 asks for consent. */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>
#include <stdlib.h>

#define LIMIT 32768
static int exists(const wchar_t *path) {
    DWORD attrs = GetFileAttributesW(path);
    return attrs != INVALID_FILE_ATTRIBUTES && !(attrs & FILE_ATTRIBUTE_DIRECTORY);
}

/* Child stdout/stderr go to a local log instead of the invisible GUI console. */
static HANDLE open_log(const wchar_t *root) {
    wchar_t dir[LIMIT], path[LIMIT];
    if (swprintf(dir, LIMIT, L"%ls\\logs", root) < 0 ||
        swprintf(path, LIMIT, L"%ls\\launcher_output.log", dir) < 0) return INVALID_HANDLE_VALUE;
    CreateDirectoryW(dir, NULL);
    SECURITY_ATTRIBUTES sa = {sizeof(sa), NULL, TRUE};
    return CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
                       &sa, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
}

/* -1 = creation/wait failure (win_error set); otherwise the child exit code. */
static long run_process(const wchar_t *exe, wchar_t *command, const wchar_t *cwd,
                        HANDLE log, DWORD *win_error) {
    STARTUPINFOW startup = {0}; PROCESS_INFORMATION process = {0};
    SECURITY_ATTRIBUTES sa = {sizeof(sa), NULL, TRUE};
    HANDLE input = INVALID_HANDLE_VALUE;
    startup.cb = sizeof(startup);
    if (log != INVALID_HANDLE_VALUE) {
        input = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                            &sa, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        if (input != INVALID_HANDLE_VALUE) {
            startup.dwFlags = STARTF_USESTDHANDLES;
            startup.hStdInput = input;
            startup.hStdOutput = log;
            startup.hStdError = log;
        }
    }
    BOOL started = CreateProcessW(exe, command, NULL, NULL,
        startup.dwFlags ? TRUE : FALSE, CREATE_NO_WINDOW, NULL, cwd, &startup, &process);
    *win_error = started ? 0 : GetLastError();
    if (input != INVALID_HANDLE_VALUE) CloseHandle(input);
    if (!started) return -1;
    CloseHandle(process.hThread);
    DWORD code = 1;
    if (WaitForSingleObject(process.hProcess, INFINITE) != WAIT_OBJECT_0 ||
        !GetExitCodeProcess(process.hProcess, &code)) {
        *win_error = GetLastError();
        CloseHandle(process.hProcess);
        return -1;
    }
    CloseHandle(process.hProcess);
    return (long)code;
}
static void report_failure(const wchar_t *stage, long code, DWORD error, int has_log) {
    wchar_t message[2048];
    swprintf(message, 2048,
        L"%ls\n\nКод процесса: %ld. Код Windows: %lu.\n\n%ls\n"
        L"Проверьте доступ к папке и свободное место; при необходимости запустите Start_XTTS.bat для диагностики.",
        stage, code, (unsigned long)error,
        has_log ? L"Подробности (если процесс успел их записать): logs\\launcher_output.log."
                : L"Не удалось открыть logs\\launcher_output.log для записи.");
    MessageBoxW(NULL, message, L"XTTS Studio — ошибка запуска", MB_OK | MB_ICONERROR);
}
int WINAPI wWinMain(HINSTANCE h, HINSTANCE prev, PWSTR args, int show) {
    (void)h; (void)prev; (void)args; (void)show;
    wchar_t root[LIMIT], python[LIMIT], gui[LIMIT], script[LIMIT], ps[LIMIT], cmd[LIMIT];
    HANDLE log = INVALID_HANDLE_VALUE;
    DWORD n = GetModuleFileNameW(NULL, root, LIMIT), error = 0;
    if (!n || n >= LIMIT) goto fail;
    wchar_t *slash = wcsrchr(root, L'\\');
    if (!slash) goto fail;
    *slash = 0;
    if (swprintf(python, LIMIT, L"%ls\\python\\runtime\\python.exe", root) < 0 ||
        swprintf(gui, LIMIT, L"%ls\\gui.py", root) < 0 ||
        swprintf(script, LIMIT, L"%ls\\bootstrap_runtime.ps1", root) < 0) goto fail;
    if (!exists(gui)) {
        MessageBoxW(NULL, L"gui.py не найден рядом с программой. Распакуйте все файлы приложения.", L"XTTS Studio", MB_OK | MB_ICONERROR);
        return 1;
    }
    log = open_log(root);
    if (!exists(python)) {
        if (!exists(script)) {
            MessageBoxW(NULL, L"Встроенный Python и установщик отсутствуют. Распакуйте полную актуальную сборку приложения.", L"XTTS Studio", MB_OK | MB_ICONERROR);
            goto fail_silent;
        }
        n = GetSystemDirectoryW(ps, LIMIT);
        if (!n || n >= LIMIT || wcslen(ps) + 45 >= LIMIT) goto fail;
        wcscat(ps, L"\\WindowsPowerShell\\v1.0\\powershell.exe");
        if (swprintf(cmd, LIMIT, L"\"%ls\" -NoProfile -ExecutionPolicy Bypass -File \"%ls\"", ps, script) < 0) goto fail;
        long result = run_process(ps, cmd, root, log, &error);
        /* 10: user declined/closed, 11: bootstrap already displayed the error. */
        if (result == 10 || result == 11) goto fail_silent;
        if (result != 0 || !exists(python)) {
            report_failure(L"Установщик Python завершился неожиданно или не создал runtime.", result, error, log != INVALID_HANDLE_VALUE);
            goto fail_silent;
        }
    }
    if (swprintf(cmd, LIMIT, L"\"%ls\" -u \"%ls\"", python, gui) < 0) goto fail;
    long result = run_process(python, cmd, root, log, &error);
    if (result != 0) {
        report_failure(L"Приложение или установка зависимостей завершились с ошибкой.", result, error, log != INVALID_HANDLE_VALUE);
        goto fail_silent;
    }
    if (log != INVALID_HANDLE_VALUE) CloseHandle(log);
    return 0;
fail:
    MessageBoxW(NULL, L"Не удалось запустить XTTS Studio. Проверьте файлы приложения и права доступа.", L"XTTS Studio", MB_OK | MB_ICONERROR);
fail_silent:
    if (log != INVALID_HANDLE_VALUE) CloseHandle(log);
    return 1;
}
