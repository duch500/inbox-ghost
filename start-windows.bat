@echo off
setlocal
cd /d "%~dp0"
title inbox-ghost
rem Nie uruchamiaj programow podlozonych w tym folderze.
set "NoDefaultCurrentDirectoryInExePath=1"

echo Uruchamiam inbox-ghost. To okno musi zostac otwarte.
echo Starting inbox-ghost. Keep this window open.
set "PY="
py -3 -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=py -3"
if not defined PY python -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

if exist ".venv\ready.txt" goto run
echo Pierwsze uruchomienie: instaluje biblioteke keyring z internetu (pypi.org).
echo First run: installing the keyring library from the internet (pypi.org).
%PY% -I -m venv .venv || goto simple
".venv\Scripts\python.exe" -I -m pip install --quiet --disable-pip-version-check "keyring>=25,<26" || goto simple
echo ok> ".venv\ready.txt"

:run
".venv\Scripts\python.exe" -m inbox_inventory %*
if errorlevel 1 pause
exit /b

:simple
echo.
echo Instalacja sie nie udala. Program dziala dalej, ale tylko z wysylka reczna.
echo Installation failed. The program still works, but only with sending by hand.
%PY% -m inbox_inventory %*
if errorlevel 1 pause
exit /b

:nopython
echo Potrzebny jest Python 3.11 lub nowszy: https://www.python.org/downloads/
echo Przy instalacji zaznacz "Add python.exe to PATH", a potem uruchom ten plik ponownie.
echo.
echo Python 3.11 or newer is needed: https://www.python.org/downloads/
echo Select "Add python.exe to PATH" during installation, then run this file again.
pause
exit /b 1
