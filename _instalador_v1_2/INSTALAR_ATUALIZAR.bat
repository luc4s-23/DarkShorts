@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
rem Prefer an existing environment if the package is extracted beside the app.
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
    if not errorlevel 1 goto LOCAL
)
if exist "..\.venv\Scripts\python.exe" (
    "..\.venv\Scripts\python.exe" -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
    if not errorlevel 1 goto PARENT
)
where.exe py >nul 2>&1
if not errorlevel 1 goto PYLAUNCHER
where.exe python >nul 2>&1
if not errorlevel 1 goto PYTHON
echo Python nao encontrado. Instale Python 3.10 ou superior e execute novamente.
set "RESULT=1"
goto END
:LOCAL
".venv\Scripts\python.exe" "%~dp0instalador.py" %*
goto RESULT
:PARENT
"..\.venv\Scripts\python.exe" "%~dp0instalador.py" %*
goto RESULT
:PYLAUNCHER
py -3 "%~dp0instalador.py" %*
goto RESULT
:PYTHON
python "%~dp0instalador.py" %*
:RESULT
set "RESULT=%ERRORLEVEL%"
:END
echo.
pause
exit /b %RESULT%
