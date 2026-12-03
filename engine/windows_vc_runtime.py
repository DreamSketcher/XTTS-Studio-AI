"""Preflight the Microsoft C++ runtime used by Windows PyTorch wheels.

Only check trusted, explicit paths; never download or execute a system installer.
This is a useful diagnostic, not a proof that all torch DLL dependencies work.
"""

import ctypes
import sys
from pathlib import Path

OFFICIAL_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
REQUIRED = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")


def _system_directory():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetSystemDirectoryW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    kernel.GetSystemDirectoryW.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    length = kernel.GetSystemDirectoryW(buffer, len(buffer))
    if not length or length >= len(buffer):
        raise OSError("Не удалось определить системную папку Windows")
    return Path(buffer.value)


def _loadable(path):
    try:
        # LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32;
        # avoid loading libraries from the current directory or user PATH.
        dll = ctypes.WinDLL(str(path), winmode=0x00000100 | 0x00000800)
        # Do not keep an existing environment's DLL locked during staged repair.
        import _ctypes

        _ctypes.FreeLibrary(dll._handle)
        return True
    except OSError:
        return False


def missing_runtime(target, *, platform=None, system_dir=None, executable=None, loadable=None):
    if (platform or sys.platform) != "win32":
        return []
    if system_dir is None:
        system_dir = _system_directory()
    executable = Path(executable or sys.executable)
    loadable = loadable or _loadable
    # PyTorch explicitly searches its own lib and the interpreter directory.
    directories = [Path(target) / "torch" / "lib", executable.parent, Path(system_dir)]
    missing = []
    for name in REQUIRED:
        if not any(
            (directory / name).is_file() and loadable(directory / name) for directory in directories
        ):
            missing.append(name)
    return missing


def runtime_explanation(missing):
    return (
        "Для PyTorch на Windows требуется Microsoft Visual C++ Redistributable x64. "
        "Не удалось загрузить: " + ", ".join(missing) + ".\n\n"
        "Это исполняемые библиотеки, а не компилятор. Установите официальный пакет "
        "Microsoft, при запросе подтвердите права администратора и перезапустите XTTS Studio "
        "(при требовании установщика — Windows).\n\n"
        f"Официальная ссылка: {OFFICIAL_URL}"
    )


def torch_dll_hint(detail):
    text = detail.lower()
    if ("winerror 126" in text or "winerror 1114" in text) and (
        "torch" in text or "c10.dll" in text
    ):
        return (
            "\n\nНе загрузилась DLL PyTorch или одна из её зависимостей. "
            "Частая причина — отсутствующий или устаревший Microsoft Visual C++ Redistributable x64; "
            f"установите/обновите его с {OFFICIAL_URL} и повторите запуск. "
            "Это не единственная возможная причина: если проблема останется, сохраните полный журнал."
        )
    return ""
