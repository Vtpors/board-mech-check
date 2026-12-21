@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"

rem Real Python on this PC (WorkBuddy bundled). Your cmd's "python" is the Windows Store stub.
set "PY=%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe"

if not exist "%PY%" (
  echo [ERROR] Python not found: %PY%
  echo Please tell your assistant to update this path in verify.bat
  if /i not "%~1"=="nopause" pause
  exit /b 1
)

echo ============================================================
echo  board-mech-check  self verification
echo  using: %PY%
echo ============================================================
echo.
echo ==== [1/6] test_geometry ====
"%PY%" tests\test_geometry.py
if errorlevel 1 goto :failed
echo.
echo ==== [2/6] verify_boards ====
"%PY%" tests\verify_boards.py
if errorlevel 1 goto :failed
echo.
echo ==== [3/6] test_checks_unit ====
"%PY%" tests\test_checks_unit.py
if errorlevel 1 goto :failed
echo.
echo ==== [4/6] run_cases ====
"%PY%" tests\run_cases.py
if errorlevel 1 goto :failed
echo.
echo ==== [5/6] app api (local web app backend) ====
"%PY%" tests\test_app_api.py
if errorlevel 1 goto :failed
echo.
echo ==== [6/6] tamper demo (break the window on purpose) ====
"%PY%" tests\tamper_demo.py
if errorlevel 1 goto :failed
echo.
echo ==== all 6 checks OK ====
echo Opening the case4 report (read these 4 points: overall PASS, holes 4/4, interface 1/1 offset 0.017 margin 1.714, warning line) ...
start "" "cases\case4_enclosure_step\out\report.md"
echo.
echo Done. Send the result to your assistant.
if /i not "%~1"=="nopause" pause
exit /b 0

:failed
echo.
echo [FAILED] Something above did not pass. Take a screenshot and send it to your assistant.
if /i not "%~1"=="nopause" pause
exit /b 1
