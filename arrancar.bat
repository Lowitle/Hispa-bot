@echo off
rem Arranca el bot desde esta carpeta, con el .venv si existe.
setlocal
cd /d "%~dp0"

set PYTHON=python
if exist ".venv\Scripts\python.exe" set PYTHON=.venv\Scripts\python.exe

if not exist ".env" (
    echo No hay .env en esta carpeta.
    echo Copia .env.example a .env y rellena TELEGRAM_BOT_TOKEN e HISPASHARE_API_TOKEN.
    pause
    exit /b 1
)

%PYTHON% comprobar.py
if errorlevel 1 (
    echo.
    echo El diagnostico ha encontrado problemas: revisa lo de arriba.
    pause
    exit /b 1
)

echo.
echo Arrancando el bot. Ctrl+C para pararlo.
%PYTHON% bot.py %*

echo.
echo El bot se ha parado.
pause
