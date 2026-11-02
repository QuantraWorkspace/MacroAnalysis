@echo off
rem Windows launcher: the first run installs dependencies, every run rebuilds and opens the app.
rem Needs Node.js and Python 3.12 or newer. The Windows counterpart of "Start Electron Terminal.command".
setlocal
cd /d "%~dp0"
title Kairos Macro Terminal

rem Windows defaults to cp1252; the scripts read and write UTF-8.
set "PYTHONUTF8=1"
set "VENV_PY=%CD%\.venv\Scripts\python.exe"
set "KAIROS_PYTHON=%VENV_PY%"
set "SETUP_MARK=.local\windows-setup-done"

where npm >nul 2>nul
if errorlevel 1 (
  echo Node.js was not found. Install the LTS version from https://nodejs.org and run this file again.
  goto :failed
)
if exist "%SETUP_MARK%" goto :build

echo First run: installing dependencies. This takes a few minutes...
set "SYS_PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 set "SYS_PY=py -3"
if defined SYS_PY goto :install
python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 set "SYS_PY=python"
if defined SYS_PY goto :install
echo Python 3.12 or newer was not found. Install it from https://www.python.org/downloads and run this file again.
goto :failed

:install
if not exist "%VENV_PY%" %SYS_PY% -m venv .venv
if errorlevel 1 goto :failed
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 goto :failed
call npm ci
if errorlevel 1 goto :failed
if not exist .env copy .env.example .env >nul
if not exist .local mkdir .local
type nul > "%SETUP_MARK%"

:build
echo Building...
call npm run build:scripts
if errorlevel 1 goto :failed
call npm run build:electron
if errorlevel 1 goto :failed
call npm run build:renderer
if errorlevel 1 goto :failed
"%VENV_PY%" scripts\build_dashboard.py
if errorlevel 1 goto :failed

echo Opening Kairos Macro Terminal. Keep this window open while you use the app.
call npx electron .
if errorlevel 1 goto :failed
exit /b 0

:failed
echo.
echo Something went wrong. Send a screenshot of this window.
pause
exit /b 1
