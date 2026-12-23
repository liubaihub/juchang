@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Please run the app once to install its dependencies.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m planner.check_model
set "result=%errorlevel%"
pause
exit /b %result%
