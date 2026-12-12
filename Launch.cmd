@echo off
setlocal
cd /d "%~dp0"
set "TEMP=%~dp0.cache\temp"
set "TMP=%TEMP%"
set "PYTHONNOUSERSITE=1"
set "PYTHONPYCACHEPREFIX=%~dp0.cache\pycache"
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Python environment is missing. Run Setup.cmd first.
    pause
    exit /b 1
)
echo Open http://127.0.0.1:8501 in your browser. Keep this console open.
echo Press Ctrl+C to stop the server.
"%~dp0.venv\Scripts\python.exe" "%~dp0main.py"
if errorlevel 1 (
    echo.
    echo The server stopped. If this was unexpected, run Verify.cmd.
    pause
)
