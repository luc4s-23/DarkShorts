@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    echo Ambiente Python nao encontrado. Execute na pasta principal do DarkShorts.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m darkshorts_studio --doctor
if errorlevel 1 (
    echo Diagnostico detectou dependencias ausentes.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m unittest discover -s tests_studio -v
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" echo Testes concluidos com sucesso.
pause
exit /b %RESULT%
