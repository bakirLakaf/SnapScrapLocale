@echo off
setlocal
title SnapScrap - install background service
cd /d "%~dp0.."

echo ==================================================
echo   SnapScrap - install background service
echo   (starts with Windows, runs every night, no cmd)
echo ==================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python was not found.
  echo         Install Python 3.10+ from python.org and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
  echo [ERROR] Python 3.10 or newer is required.
  pause
  exit /b 1
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo [ERROR] FFmpeg was not found in PATH.
  echo         Install it, for example:  winget install Gyan.FFmpeg
  echo         then close this window and run this file again.
  pause
  exit /b 1
)

set "PORT="
set /p "PORT=Control port for the service [5000]: "
if not defined PORT set "PORT=5000"

echo.
echo Installing requirements (the first time can take a few minutes)...
python -m pip install --upgrade pip >nul 2>nul
python -m pip install -r requirements.txt -r content_engine\requirements.txt
if errorlevel 1 (
  echo [ERROR] pip install failed. Check your internet connection and try again.
  pause
  exit /b 1
)

echo.
python local_service\install.py install --port %PORT%
if errorlevel 1 (
  echo.
  echo [WARNING] Something went wrong. Read the messages above.
  pause
  exit /b 1
)

echo.
echo Done. The service is running in the background. You can close this window.
pause
