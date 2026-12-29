@echo off
setlocal
title SnapScrap - remove background service
cd /d "%~dp0.."

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python was not found.
  pause
  exit /b 1
)

python local_service\install.py uninstall
echo.
pause
