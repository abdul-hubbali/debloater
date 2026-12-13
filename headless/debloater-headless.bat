@echo off
REM Debloater, terminal-only mode (no browser). Run from Command Prompt or PowerShell.
REM Usage: debloater-headless.bat [--list] [--preset minimal^|recommended] [--yes] [--undo latest] ...
REM Run debloater-headless.bat --help for every option.
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && (py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3")
if not defined PY where python >nul 2>nul && (python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python")
if not defined PY (
  echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/ and run this again.
  exit /b 2
)

%PY% debloater_headless.py %*
exit /b %ERRORLEVEL%
