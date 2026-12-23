@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".tmp" mkdir ".tmp"
if not exist ".tmp" exit /b 1
set "TEMP=%CD%\.tmp"
set "TMP=%TEMP%"
python -B -m src.main
set "rc=%ERRORLEVEL%"
pause
exit /b %rc%
