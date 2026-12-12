@echo off
setlocal
cd /d "%~dp0"
set "TEMP=%~dp0.cache\temp"
set "TMP=%TEMP%"
set "PYTHONNOUSERSITE=1"
set "PYTHONPYCACHEPREFIX=%~dp0.cache\pycache"
".venv\Scripts\python.exe" scripts\verify.py
if errorlevel 1 (
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pytest --basetemp=.cache\pytest-temp
if errorlevel 1 (
    pause
    exit /b 1
)
echo.
echo Verification passed.
pause
