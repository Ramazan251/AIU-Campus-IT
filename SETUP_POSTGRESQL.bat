@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
set "AIU_PYTHON=python"
if exist "%~dp0.venv\Scripts\python.exe" set "AIU_PYTHON=%~dp0.venv\Scripts\python.exe"
"%AIU_PYTHON%" -c "import psycopg; import PySide6; import argon2; import barcode" >nul 2>nul
if not errorlevel 1 goto ready
"%AIU_PYTHON%" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto failed
:ready
"%AIU_PYTHON%" "%~dp0tools\setup_postgres.py" --local
if errorlevel 1 goto failed
echo.
echo PostgreSQL is ready. Open OPEN_POSTGRESQL.bat.
pause
exit /b 0
:failed
echo Setup was not completed. Read the message above. Do not delete data\inventory.db.
pause
exit /b 1
