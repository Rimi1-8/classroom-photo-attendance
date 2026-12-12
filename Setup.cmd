@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1"
if errorlevel 1 (
    echo Setup failed. See the error above.
    pause
    exit /b 1
)
echo.
echo Setup completed. Double-click Launch.cmd to start.
pause
