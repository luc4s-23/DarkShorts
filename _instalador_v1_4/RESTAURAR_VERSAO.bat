@echo off
call "%~dp0INSTALAR_ATUALIZAR.bat" --rollback %*
exit /b %ERRORLEVEL%
