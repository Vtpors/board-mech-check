@echo off
rem Rebuild "板卡检查助手.exe" (PyInstaller onefile, bundles Python runtime).
rem Run this after changing code under ui\ or src\; needs network only the first time (pip install pyinstaller).
cd /d "%~dp0"
set "PY=%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -m pip install --quiet pyinstaller
"%PY%" -m PyInstaller --noconfirm --clean --onefile --noconsole --name bmc_app --distpath app_out\dist --workpath "..\.workbuddy\pybuild\work" --specpath "..\.workbuddy\pybuild" ui\server.py
if errorlevel 1 goto fail
copy /y "app_out\dist\bmc_app.exe" "板卡检查助手.exe" >nul
echo [OK] 已更新 板卡检查助手.exe
pause
exit /b 0
:fail
echo [FAIL] 打包失败，请看上面的输出
pause
exit /b 1
