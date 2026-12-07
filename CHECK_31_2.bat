@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run OPEN_AIU_V3_1_2.bat once to create this folder's Python environment.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" tools\check_312.py
set RESULT=%ERRORLEVEL%
echo.
echo Results are in docs\test_312_results.json. Skipped tests are NOT passed tests.
pause
exit /b %RESULT%
