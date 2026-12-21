@echo off
chcp 65001 >nul
cd /d "%~dp0"
set /a n=0
:retry
set /a n+=1
echo 第 %n% 次尝试推送...
git push origin main feat/hole-model-checks
if not errorlevel 1 goto ok
if %n% GEQ 6 goto fail
echo.
echo 失败（常见原因：梯子/代理波动），5 秒后自动重试...
timeout /t 5 /nobreak >nul
goto retry
:ok
echo.
echo 推送成功：main 和 feat/hole-model-checks 都已同步到 GitHub
pause
exit /b 0
:fail
echo.
echo 6 次都失败了：请检查梯子/代理是否打开，然后再双击本文件
pause
exit /b 1
