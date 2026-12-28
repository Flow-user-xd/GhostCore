@echo off
:: Sets PY to a command that starts Python 3.10 or newer, or leaves it empty.
:: Looking for python.exe is not enough: Windows brings one of its own that only opens the Microsoft Store.  So every candidate has to say its version.
:: "call", because python can be a batch file itself (pyenv): started without it, that one would never come back here.
set "PY="
call :try python
if not defined PY call :try py -3
if not defined PY call :try "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY call :try "%ProgramFiles%\Python313\python.exe"
exit /b 0

:try
call %* -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if %errorlevel% equ 0 set "PY=%*"
exit /b 0
