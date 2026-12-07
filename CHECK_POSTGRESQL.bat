@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
set "AIU_PYTHON=python"
if exist "%~dp0.venv\Scripts\python.exe" set "AIU_PYTHON=%~dp0.venv\Scripts\python.exe"
"%AIU_PYTHON%" "%~dp0tools\check_312.py" --postgres %*
set "AIU_RESULT=%ERRORLEVEL%"
echo Results: docs\test_312_results.json. Skipped tests are NOT passed tests.
pause
exit /b %AIU_RESULT%
