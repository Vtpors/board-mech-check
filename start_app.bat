@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYW=%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\pythonw.exe"
if not exist "%PYW%" set "PYW=%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PYW%" (
  echo [ERROR] Python not found. Tell your assistant to update start_app.bat
  pause
  exit /b 1
)
start "" "%PYW%" "%~dp0ui\server.py"
exit /b 0
