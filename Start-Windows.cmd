@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
set "options="
if /i "%~1"=="--no-browser" set "options=--no-browser"
"%~dp0runtime\python.exe" -X utf8 "%~dp0install.py" settings %options%
if errorlevel 1 pause
