@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0gui.py" goto missing_gui
if not exist "%~dp0python\runtime\python.exe" call :bootstrap
if not exist "%~dp0python\runtime\python.exe" goto missing_runtime
"%~dp0python\runtime\python.exe" "%~dp0gui.py"
if errorlevel 1 (
    echo.
    echo XTTS Studio stopped with an error. See the messages above and logs.
    pause
    exit /b 1
)
exit /b 0

:bootstrap
if not exist "%~dp0bootstrap_runtime.ps1" exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0bootstrap_runtime.ps1"
exit /b %errorlevel%

:missing_runtime
echo ERROR: Bundled Python not found:
echo "%~dp0python\runtime\python.exe"
echo.
echo Python was not installed. Retry and approve setup, or use the full package.
echo Put BOTH .7z.001 and .7z.002 in one folder and extract the .001 using 7-Zip.
echo Run the launcher next to gui.py and the python folder in the extracted app.
echo https://github.com/DreamSketcher/XTTS-Studio-AI/releases/tag/v1.1.100
echo.
echo Do not copy a system python.exe into this folder.
pause
exit /b 1

:missing_gui
echo ERROR: gui.py not found next to this launcher:
echo "%~dp0gui.py"
echo Extract the complete app and run this launcher from the extracted app folder.
pause
exit /b 1
