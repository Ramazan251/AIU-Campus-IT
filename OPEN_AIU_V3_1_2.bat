@echo off
chcp 65001 >nul
set PYTHONUTF8=1
setlocal
cd /d "%~dp0"
title AIU Campus IT 3.1.2
 echo AIU CAMPUS IT 3.1.2
 echo Folder: %~dp0
 echo.
if not exist "%~dp0inventory_app\premium_window.py" goto incomplete
if not exist "%~dp0assets\aiu\aiu_atrium.jpg" goto incomplete
if exist "%~dp0.venv\Scripts\python.exe" goto check
 echo Creating a local Python environment...
where py >nul 2>nul
if errorlevel 1 goto fallback
py -3 -m venv "%~dp0.venv"
if errorlevel 1 goto failed
goto check
:fallback
python -m venv "%~dp0.venv"
if errorlevel 1 goto failed
:check
"%~dp0.venv\Scripts\python.exe" -c "from PySide6.QtWidgets import QApplication; from barcode import Code128; from argon2 import PasswordHasher; import psycopg, qrcode" >nul 2>nul
if not errorlevel 1 goto start
 echo Installing libraries into THIS folder only. Internet is required.
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto failed
:start
"%~dp0.venv\Scripts\python.exe" "%~dp0main.py" %*
if errorlevel 1 goto failed
exit /b 0
:incomplete
 echo Extract the WHOLE ZIP. main.py, inventory_app and assets must stay together.
pause
exit /b 1
:failed
 echo.
 echo Startup failed. The precise error is shown above.
 echo Keep this window open and copy the error text.
 echo Read START_HERE_KZ.txt. Do not delete data/inventory.db.
pause
exit /b 1
