@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul
"%~dp0runtime\python.exe" -X utf8 "%~dp0check_devices.py"
set "result=%errorlevel%"
if not "%result%"=="0" echo FAIL - please keep the error message above.
if /i not "%~1"=="--ci" pause
exit /b %result%
