@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
if not exist ".venv\Scripts\python.exe" (
    echo Ambiente Python nao encontrado. Execute o instalador primeiro.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m darkshorts_studio.portability
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
