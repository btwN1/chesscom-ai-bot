@echo off
setlocal EnableExtensions
chcp 65001 >nul
title CHESS BOT - setup
cd /d "%~dp0"

set "NO_PAUSE="
if /i "%~1"=="--no-pause" set "NO_PAUSE=1"

echo.
echo  CHESS BOT - первичная настройка
echo  ================================
echo.

rem ---------- 1. Python 3.10+ ----------
set "PY_CMD="
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if not defined PY_CMD (
  py -3.12 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY_CMD=py -3.12"
)
if not defined PY_CMD (
  py -3.11 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY_CMD=py -3.11"
)
if not defined PY_CMD (
  py -3.10 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY_CMD=py -3.10"
)
if not defined PY_CMD goto :no_python
for /f "delims=" %%V in ('%PY_CMD% -c "import sys; print('.'.join(map(str, sys.version_info[:3])))"') do set "PY_VER=%%V"
echo [1/3] Python %PY_VER% найден

rem ---------- 2. venv + dependencies ----------
if not exist ".venv\Scripts\python.exe" (
  echo [2/3] Создаю виртуальное окружение .venv...
  %PY_CMD% -m venv ".venv"
  if errorlevel 1 goto :fail_venv
)
".venv\Scripts\python.exe" -c "import chess, playwright" >nul 2>nul
if errorlevel 1 (
  echo [2/3] Ставлю зависимости ^(pip install -r requirements.txt^)...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --upgrade pip >nul 2>nul
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 goto :fail_pip
) else (
  echo [2/3] Зависимости уже установлены
)

rem ---------- 3. Stockfish 19 ----------
set "SF_OK="
if exist "stockfish.exe" (
  ".venv\Scripts\python.exe" -c "import subprocess,sys; p=subprocess.run([r'stockfish.exe'],input='uci\nquit\n',text=True,encoding='utf-8',errors='replace',capture_output=True,timeout=25,creationflags=0x08000000); sys.exit(0 if 'uciok' in p.stdout else 1)" >nul 2>nul
  if not errorlevel 1 set "SF_OK=1"
)
if defined SF_OK (
  echo [3/3] Stockfish уже на месте
  goto :checks
)
echo [3/3] Скачиваю Stockfish 19 с официального GitHub ^(~80 МБ^)...
set "SF_URL=https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip"
set "SF_ZIP=%TEMP%\chesscom-ai-bot-sf19.zip"
set "SF_DIR=%TEMP%\chesscom-ai-bot-sf19"
if exist "%SF_ZIP%" del /f /q "%SF_ZIP%" >nul 2>nul
if exist "%SF_DIR%" rmdir /s /q "%SF_DIR%" >nul 2>nul
where curl.exe >nul 2>nul
if not errorlevel 1 (
  curl.exe -L --fail --retry 3 --retry-delay 2 -o "%SF_ZIP%" "%SF_URL%"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri $env:SF_URL -OutFile $env:SF_ZIP -UseBasicParsing"
)
if errorlevel 1 goto :fail_sf
if not exist "%SF_ZIP%" goto :fail_sf
echo       Распаковываю...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; Expand-Archive -LiteralPath $env:SF_ZIP -DestinationPath $env:SF_DIR -Force"
if errorlevel 1 goto :fail_sf
set "SF_SRC="
for /f "delims=" %%F in ('dir /b /s "%SF_DIR%\stockfish-windows-*.exe" 2^>nul') do if not defined SF_SRC set "SF_SRC=%%F"
if not defined SF_SRC goto :fail_sf
copy /y "%SF_SRC%" "stockfish.exe.tmp" >nul
if errorlevel 1 goto :fail_sf
move /y "stockfish.exe.tmp" "stockfish.exe" >nul
if errorlevel 1 goto :fail_sf
del /f /q "%SF_ZIP%" >nul 2>nul
rmdir /s /q "%SF_DIR%" >nul 2>nul
".venv\Scripts\python.exe" -c "import subprocess,sys; p=subprocess.run([r'stockfish.exe'],input='uci\nquit\n',text=True,encoding='utf-8',errors='replace',capture_output=True,timeout=25,creationflags=0x08000000); sys.exit(0 if 'uciok' in p.stdout else 1)" >nul 2>nul
if errorlevel 1 goto :fail_sf
echo       Stockfish 19 готов

:checks
set "YX_FOUND="
if exist "%LOCALAPPDATA%\Yandex\YandexBrowser\Application\browser.exe" set "YX_FOUND=1"
if exist "%PROGRAMFILES%\Yandex\YandexBrowser\Application\browser.exe" set "YX_FOUND=1"
if exist "%PROGRAMFILES(X86)%\Yandex\YandexBrowser\Application\browser.exe" set "YX_FOUND=1"
if not defined YX_FOUND (
  echo.
  echo [!] Яндекс Браузер не найден. Установи его: https://browser.yandex.ru/
)
if not exist "%LOCALAPPDATA%\Yandex\YandexBrowser\User Data" (
  echo.
  echo [!] Профиль Яндекса ещё не создан: запусти Яндекс Браузер один раз и закрой его.
)
echo.
echo  ГОТОВО! Теперь запусти start_chess_bot.bat
echo  При первом старте Яндекс сам перезапустится с отладочным портом.
echo.
if not defined NO_PAUSE pause
exit /b 0

:no_python
echo [ОШИБКА] Не найден Python 3.10 или новее.
echo Установи его с https://www.python.org/downloads/windows/
echo В установщике обязательно отметь "Add python.exe to PATH".
if not defined NO_PAUSE pause
exit /b 1

:fail_venv
echo.
echo [ОШИБКА] Не удалось создать .venv. Проверь установку Python и права на папку.
if not defined NO_PAUSE pause
exit /b 1

:fail_pip
echo.
echo [ОШИБКА] Не удалось установить зависимости. Проверь интернет и запусти setup.bat ещё раз.
if not defined NO_PAUSE pause
exit /b 1

:fail_sf
if exist "stockfish.exe.tmp" del /f /q "stockfish.exe.tmp" >nul 2>nul
echo.
echo [ОШИБКА] Не удалось скачать или распаковать Stockfish 19.
echo Проверь интернет и запусти setup.bat ещё раз.
echo Ручной вариант: https://stockfishchess.org/download/ - положи stockfish.exe рядом с chess_app.py
if not defined NO_PAUSE pause
exit /b 1
