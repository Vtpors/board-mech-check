@echo off
cd /d "%~dp0"
set /a n=0
:retry
set /a n+=1
echo [push] try %n% ...
git push origin main feat/hole-model-checks
if not errorlevel 1 goto ok
if %n% GEQ 6 goto fail
echo [push] failed (proxy/VPN?), retry in 5s ...
ping -n 6 127.0.0.1 >nul
goto retry
:ok
echo [push] OK: main and feat/hole-model-checks are up to date
pause
exit /b 0
:fail
echo [push] FAILED 6 times: check your VPN/proxy, then double-click this file again
pause
exit /b 1
