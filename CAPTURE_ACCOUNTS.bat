@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Open OPEN_AIU_V3_1.bat once to install dependencies, then close the app.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" tools\capture_accounts.py
pause
