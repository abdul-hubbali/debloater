@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -m debloater %*
  goto done
)

where python >nul 2>nul
if %errorlevel%==0 (
  python -m debloater %*
  goto done
)

echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/
echo Tick "Add python.exe to PATH" during setup, then run this file again.
pause
exit /b 1

:done
if errorlevel 1 pause
endlocal
