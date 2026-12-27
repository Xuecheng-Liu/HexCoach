@echo off
cd /d "%~dp0"
title HexCoach - NA ARAM Mayhem Second-Monitor Assistant
if not exist ".venv\Scripts\python.exe" (
    echo [HexCoach] Creating Python virtual environment...
    python -m venv .venv
    .venv\Scripts\pip.exe install -r requirements.txt
)
echo [HexCoach] Starting Second-Monitor Dashboard on http://127.0.0.1:8765 ...
.venv\Scripts\python.exe -m hextool
pause
