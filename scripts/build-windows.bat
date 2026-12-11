@echo off
setlocal
cd /d "%~dp0\.."

python -m pip install --upgrade pyinstaller || goto fail
python -m PyInstaller --noconfirm --clean --onefile --name Debloater --add-data "web;web" run.py || goto fail

echo.
echo Built: dist\Debloater.exe
goto done

:fail
echo Build failed.
pause
exit /b 1

:done
endlocal
