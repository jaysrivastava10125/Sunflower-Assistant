@echo off
setlocal
title Sunflower — Neural HUD
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [X] Sunflower venv missing at "%~dp0.venv\Scripts\python.exe".
  pause
  exit /b 1
)

echo Starting Sunflower Control Hub + Windows Agent (8000 / 8001)...
start "Sunflower Hub" /min ".venv\Scripts\python.exe" scripts\run_local.py

echo Starting Sunflower Voice Brain (LiveKit pre-warmed worker)...
start "Sunflower Voice" /min ".venv\Scripts\python.exe" -m sunflower_voice_brain.agent dev

timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:8000/ui"
echo Sunflower launched. Close minimized terminal windows to stop.
timeout /t 4 >nul
exit /b 0
