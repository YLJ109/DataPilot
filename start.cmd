@echo off
setlocal
cd /d "%~dp0"
if not exist "backend\.venv\Scripts\python.exe" (
    echo Missing backend virtual environment. Run uv sync in backend.
    pause
    exit /b 1
)
"backend\.venv\Scripts\python.exe" -X utf8 -u scripts\start_local.py
if errorlevel 1 (
    pause
    exit /b 1
)
