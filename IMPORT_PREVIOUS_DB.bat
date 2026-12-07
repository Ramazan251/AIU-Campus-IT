@echo off
cd /d "%~dp0"
 echo Close both application versions before continuing.
if exist ".venv\Scripts\python.exe" (
 ".venv\Scripts\python.exe" tools\import_previous.py %*
) else (
 python tools\import_previous.py %*
)
pause
