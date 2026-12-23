@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -c "import langchain, langchain_openai, dotenv, fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" run.py %*
if errorlevel 1 goto fail
exit /b
:fail
echo Startup failed. Please check Python and the messages above.
pause
exit /b 1
