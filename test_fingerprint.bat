@echo off
:: Opens a profile on a few test sites (python test_fingerprint.py --help shows the choices).
title GhostCore - fingerprint test
cd /d "%~dp0"
call "%~dp0tools\find_python.bat"
if not defined PY goto :no_python
call %PY% test_fingerprint.py %*
if %errorlevel% equ 0 exit /b 0
echo.
echo   The test did not run to its end (see above).
pause
exit /b 1

:no_python
echo   No Python 3.10 or newer was found. Please run start.bat once: it installs it.
pause
exit /b 1
