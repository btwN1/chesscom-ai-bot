@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set "NEED_SETUP="
if not exist ".venv\Scripts\pythonw.exe" set "NEED_SETUP=1"
if not exist ".venv\Scripts\python.exe" set "NEED_SETUP=1"
if not exist "stockfish.exe" set "NEED_SETUP=1"
if not defined NEED_SETUP (
  ".venv\Scripts\python.exe" -c "import chess, playwright" >nul 2>nul
  if errorlevel 1 set "NEED_SETUP=1"
)

if defined NEED_SETUP (
  call "%~dp0setup.bat" --no-pause
  if errorlevel 1 (
    echo.
    echo Не удалось подготовить окружение. Исправь ошибку выше и запусти снова.
    pause
    exit /b 1
  )
)

start "" ".venv\Scripts\pythonw.exe" "%~dp0chess_app.py"
exit /b 0
