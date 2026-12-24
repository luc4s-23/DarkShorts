@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    echo Ambiente Python nao encontrado. Execute na pasta principal do DarkShorts.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m darkshorts_studio
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
