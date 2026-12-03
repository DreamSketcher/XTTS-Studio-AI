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
static int run_process(const wchar_t *exe, wchar_t *command, const wchar_t *cwd, int wait) {
    STARTUPINFOW startup = {0}; PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(exe, command, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, cwd, &startup, &process)) return 0;
    CloseHandle(process.hThread);
    if (wait) {
        DWORD code = 1;
        if (WaitForSingleObject(process.hProcess, INFINITE) == WAIT_OBJECT_0)
            GetExitCodeProcess(process.hProcess, &code);
        CloseHandle(process.hProcess);
        return code == 0;
    }
    CloseHandle(process.hProcess);
    return 1;
}
int WINAPI wWinMain(HINSTANCE h, HINSTANCE prev, PWSTR args, int show) {
    (void)h; (void)prev; (void)args; (void)show;
    wchar_t root[LIMIT], python[LIMIT], gui[LIMIT], script[LIMIT], ps[LIMIT], cmd[LIMIT];
    DWORD n = GetModuleFileNameW(NULL, root, LIMIT);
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
    if (!exists(python)) {
        if (!exists(script)) {
            MessageBoxW(NULL, L"Встроенный Python и установщик отсутствуют. Распакуйте полную актуальную сборку приложения.", L"XTTS Studio", MB_OK | MB_ICONERROR);
            return 1;
        }
        n = GetSystemDirectoryW(ps, LIMIT);
        if (!n || n >= LIMIT || wcslen(ps) + 45 >= LIMIT) goto fail;
        wcscat(ps, L"\\WindowsPowerShell\\v1.0\\powershell.exe");
        if (swprintf(cmd, LIMIT, L"\"%ls\" -NoProfile -ExecutionPolicy Bypass -File \"%ls\"", ps, script) < 0) goto fail;
        if (!run_process(ps, cmd, root, 1) || !exists(python)) return 1;
    }
    if (swprintf(cmd, LIMIT, L"\"%ls\" \"%ls\"", python, gui) < 0) goto fail;
    if (!run_process(python, cmd, root, 0)) goto fail;
    return 0;
fail:
    MessageBoxW(NULL, L"Не удалось запустить XTTS Studio. Проверьте файлы приложения и права доступа.", L"XTTS Studio", MB_OK | MB_ICONERROR);
    return 1;
}
