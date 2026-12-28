@echo off
:: Starts GhostCore: finds Python, installs what is missing, starts the server (icon beside the clock).
:: start.bat --window  keeps the server in this window; closing the window ends GhostCore.
:: start.bat --check   goes through all steps without starting the server and without asking or waiting (used by the tests).
title GhostCore Studio
cd /d "%~dp0"
set "CHECK_ONLY="
set "IN_WINDOW="
if /i "%~1"=="--check" set "CHECK_ONLY=1"
if /i "%~1"=="--window" set "IN_WINDOW=1"

echo ===================================================================
echo   GhostCore Studio
echo ===================================================================
echo.

:: 1. Python
call "%~dp0tools\find_python.bat"
if defined PY goto :python_ready
if defined CHECK_ONLY echo check: no Python 3.10 or newer
if defined CHECK_ONLY exit /b 2
echo   [!] No Python 3.10 or newer was found. GhostCore needs it.
echo       (The "python" that Windows itself brings only opens the Microsoft Store.)
echo.
set "ANSWER=Y"
set /p "ANSWER=Install Python 3.13 now? [Y/N] (Enter = Y): "
if /i "%ANSWER:~0,1%"=="N" goto :no_python
echo.
where winget >nul 2>nul
if %errorlevel% neq 0 goto :python_installer
echo [*] Installing Python 3.13 with the Windows package manager ...
winget install --id Python.Python.3.13 -e --accept-package-agreements --accept-source-agreements
if %errorlevel% equ 0 goto :python_look_again

:python_installer
echo [*] Downloading the installer from python.org ...
set "INSTALLER=%TEMP%\ghostcore_python_3.13.17.exe"
powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; (New-Object System.Net.WebClient).DownloadFile('https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe', $env:INSTALLER)"
echo [*] Checking its digital signature ...
powershell -NoProfile -Command "$s = Get-AuthenticodeSignature -LiteralPath $env:INSTALLER; if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -like '*Python Software Foundation*') { exit 0 } else { exit 1 }"
if %errorlevel% neq 0 goto :installer_refused
echo [*] Installing ...
"%INSTALLER%" /passive PrependPath=1 Include_test=0
del "%INSTALLER%" >nul 2>nul

:python_look_again
call "%~dp0tools\find_python.bat"
if defined PY goto :python_ready
echo.
echo   Python still cannot be found.
echo   If the installation above went through: close this window and start GhostCore again.
echo.
pause
exit /b 1

:python_ready
echo [1/3] Python:
call %PY% --version

:: 2. The packages in requirements.txt.  pip runs only when one is missing or does not fit.
echo [2/3] Packages:
call %PY% tools\check_requirements.py
if %errorlevel% equ 0 goto :packages_ready
if defined CHECK_ONLY echo check: a package is missing
if defined CHECK_ONLY exit /b 3
call %PY% -m pip install --disable-pip-version-check -r requirements.txt
call %PY% tools\check_requirements.py
if %errorlevel% equ 0 goto :packages_ready
echo.
echo   [!] The packages could not be installed (see above). Is this PC online?
echo       By hand:  %PY% -m pip install -r requirements.txt
echo.
pause
exit /b 1

:packages_ready
:: 3. The browser engine
echo [3/3] Browser engine:
if exist "browser_core\chrome.exe" goto :engine_ready
if defined CHECK_ONLY echo check: the browser engine is missing
if defined CHECK_ONLY exit /b 4
echo   [!] The portable browser (ungoogled-chromium) is not installed yet. Profiles run in it.
echo.
set "ANSWER=Y"
set /p "ANSWER=Choose a version and install it now? [Y/N] (Enter = Y): "
if /i "%ANSWER:~0,1%"=="N" goto :without_engine
call %PY% setup_portable_chromium.py --interactive
if exist "browser_core\chrome.exe" goto :engine_ready
echo.
echo   [!] The browser was not installed (see above).
echo       You can also install it later in the dashboard, or with switch_engine.bat.
echo.

:without_engine
echo   Going on without it: profiles cannot be opened until it is there.
goto :start

:in_window
echo   Starting. The dashboard opens in your browser by itself; keep this window open.
echo.
(
call %PY% server.py
echo.
echo   GhostCore has stopped.
pause
exit /b 0
)
:: (In brackets, so that it is read as a whole: this file may be replaced by a newer one while GhostCore runs.)

:engine_ready
echo   ready

:start
echo.
if defined CHECK_ONLY echo check: everything is there
if defined CHECK_ONLY exit /b 0
if defined IN_WINDOW goto :in_window
echo   Starting. The dashboard opens in your browser by itself.
echo.
call %PY% tools\start_in_tray.py
if %errorlevel% neq 0 goto :did_not_start
echo   This window closes by itself.
ping -n 7 127.0.0.1 >nul
exit /b 0

:did_not_start
echo.
echo   [!] GhostCore did not start (see above). The file ghostcore.log says more.
echo.
pause
exit /b 1

:installer_refused
if exist "%INSTALLER%" del "%INSTALLER%"
echo.
echo   [!] The installer could not be downloaded, or its signature is not valid. It was deleted and not started.

:no_python
echo.
echo   Please install Python 3.10 or newer from https://www.python.org/downloads/
echo   (tick "Add python.exe to PATH") and start GhostCore again.
echo.
pause
exit /b 1
