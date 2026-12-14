@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
set "PYTHONUTF8=1"
echo KnowledgeSync - Windows
echo   1  Schedule manager and settings
echo   2  Sync once
echo   3  Install or resume scheduled sync
echo   4  Stop scheduled sync
echo   5  Show status
echo   6  Reconnect Feishu
echo   7  Exit
echo   8  Open Agent course
echo   9  Visual design and image collaboration
choice /c 123456789 /n /m "Choose: "
if errorlevel 9 goto creative
if errorlevel 8 (
  start "" "%~dp0Agent-Lab.html"
  exit /b 0
)
if errorlevel 7 exit /b 0
if errorlevel 6 (set "action=reconnect") else if errorlevel 5 (set "action=status") else if errorlevel 4 (set "action=stop") else if errorlevel 3 (set "action=install") else if errorlevel 2 (set "action=once") else (set "action=settings")
goto launch
:creative
set "action=creative"
:launch
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" -X utf8 "%~dp0install.py" %action%
  goto done
)
where py.exe >nul 2>nul
if errorlevel 1 (
  python -X utf8 "%~dp0install.py" %action%
) else (
  py -3 -X utf8 "%~dp0install.py" %action%
)
:done
set "result=%errorlevel%"
pause
exit /b %result%
