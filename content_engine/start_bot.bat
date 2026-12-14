@echo off
setlocal
title Content Engine - local test
cd /d "%~dp0.."

echo ============================================
echo   Content Engine - local test (no server)
echo ============================================

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found. Install Python 3.10+ and tick "Add to PATH".
    pause
    exit /b 1
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [ERROR] FFmpeg not found. Install it and add it to PATH.
    pause
    exit /b 1
)

echo Installing requirements...
python -m pip install -q -r content_engine\requirements.txt
if errorlevel 1 (
    echo [ERROR] pip install failed.
    pause
    exit /b 1
)

set "SNAPS="
set /p SNAPS=Snaps folder (1.mp4, 2.mp4 ...):
if not defined SNAPS (
    echo [ERROR] No folder given.
    pause
    exit /b 1
)
set "SNAPS=%SNAPS:"=%"

set "MAXC=5"
set /p MAXC=Max clips [5]:

set PYTHONUTF8=1
python -m content_engine "%SNAPS%" --max %MAXC%
echo.
pause
