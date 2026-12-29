@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0gui.py" goto missing_gui
if exist "%~dp0python\runtime\python.exe" goto launch
call :bootstrap
if errorlevel 11 goto bootstrap_reported
if errorlevel 10 goto bootstrap_cancelled
if errorlevel 1 goto bootstrap_failed
if not exist "%~dp0python\runtime\python.exe" goto missing_runtime
:launch
"%~dp0python\runtime\python.exe" -u "%~dp0gui.py"
if errorlevel 1 (
    echo.
    echo XTTS Studio stopped with an error. See the messages above and logs.
    pause
    exit /b 1
)
exit /b 0

:bootstrap
if not exist "%~dp0bootstrap_runtime.ps1" exit /b 1
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0bootstrap_runtime.ps1"
exit /b %errorlevel%

:bootstrap_reported
echo Python setup reported an error. Review the error window and logs\bootstrap_runtime_error.log if available.
pause
exit /b 1

:bootstrap_cancelled
echo Python setup was cancelled or is already running in another window.
pause
exit /b 0

:bootstrap_failed
echo ERROR: Python setup stopped unexpectedly. Check the console output above.
echo Check logs\bootstrap_runtime_error.log if available, folder permissions and free space.
pause
exit /b 1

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
