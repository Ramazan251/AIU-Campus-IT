@echo off
chcp 65001 >nul
set PYTHONUTF8=1
call "%~dp0OPEN_AIU_V3.bat" %*
