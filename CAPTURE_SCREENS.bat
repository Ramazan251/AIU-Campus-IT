@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Install first using OPEN_AIU_V3.bat.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" tools\capture_screens.py
pause
