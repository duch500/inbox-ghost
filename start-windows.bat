@echo off
rem Uruchamia inbox-ghost dwuklikiem. / Starts inbox-ghost with a double click.
rem Teksty PL i EN / PL and EN messages: inbox_inventory\start_messages
setlocal
cd /d "%~dp0"
title inbox-ghost
rem Nie uruchamiaj obcych plikow z tego folderu. / Do not run foreign files from this folder.
set "NoDefaultCurrentDirectoryInExePath=1"
set "MSG=inbox_inventory\start_messages"
if not exist "%MSG%\starting.txt" goto notunpacked
rem Polskie znaki w tym oknie. / Polish letters in this window.
chcp 65001 >nul 2>nul

set "PY="
py -3 -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=py -3"
if not defined PY python -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

type "%MSG%\starting.txt"
if exist ".venv\ready.txt" goto run
type "%MSG%\first_run.txt"
%PY% -I -m venv .venv || goto simple
".venv\Scripts\python.exe" -I -m pip install --quiet --disable-pip-version-check "keyring>=25,<26" || goto simple
echo ok> ".venv\ready.txt"

:run
".venv\Scripts\python.exe" -m inbox_inventory %*
if errorlevel 1 goto error
exit /b 0

:simple
type "%MSG%\install_failed.txt"
%PY% -m inbox_inventory %*
if errorlevel 1 goto error
exit /b 0

:error
type "%MSG%\error.txt"
pause >nul
exit /b 1

:nopython
type "%MSG%\no_python.txt"
pause
exit /b 1

:notunpacked
echo.
echo   POLSKI
echo   Najpierw rozpakuj pobrany plik ZIP: kliknij go prawym przyciskiem myszy
echo   i wybierz "Wyodrebnij wszystkie". Potem uruchom ten plik z nowego folderu.
echo.
echo   ENGLISH
echo   Unpack the downloaded ZIP file first: right-click it and choose
echo   "Extract All". Then run this file from the new folder.
echo.
pause
exit /b 1
