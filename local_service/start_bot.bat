@echo off
setlocal
title SnapScrap - service (console mode)
cd /d "%~dp0.."

rem Runs the same service in this window, to test or watch the logs live.
rem Normally you do not need this: install_service.bat runs it in the background.

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python was not found. Install Python 3.10+ and add it to PATH.
  pause
  exit /b 1
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo [ERROR] FFmpeg was not found in PATH. Example:  winget install Gyan.FFmpeg
  pause
  exit /b 1
)

set "PORT="
set /p "PORT=Control port [5000]: "
if not defined PORT set "PORT=5000"

echo Checking requirements...
python -m pip install -q -r requirements.txt -r content_engine\requirements.txt
if errorlevel 1 (
  echo [ERROR] pip install failed.
  pause
  exit /b 1
)

echo.
echo If the background service is already running on this port, this window exits.
echo Press Ctrl+C to stop.
echo.
python local_service\snapscrap_service.py --console
pause
