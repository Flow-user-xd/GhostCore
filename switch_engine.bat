@echo off
:: Installs another version of the portable browser, or goes back to the one before (setup_portable_chromium.py --rollback).
title GhostCore - browser version
cd /d "%~dp0"
call "%~dp0tools\find_python.bat"
if not defined PY goto :no_python
call %PY% setup_portable_chromium.py --interactive
echo.
pause
exit /b 0

:no_python
echo   No Python 3.10 or newer was found. Please run start.bat once: it installs it.
pause
exit /b 1
