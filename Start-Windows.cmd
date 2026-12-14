@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
"%~dp0runtime\python.exe" -X utf8 "%~dp0install.py" settings
if errorlevel 1 pause
