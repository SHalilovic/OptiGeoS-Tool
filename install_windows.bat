@echo off
setlocal EnableExtensions
rem ===========================================================================
rem  OptiGeoS BHE Planning Tool - one-time set-up on Windows
rem  Needs Python 3.11 or newer (tested with 3.13) from https://www.python.org
rem  Creates a Python environment in the folder .venv next to this file,
rem  installs the packages and puts an "OptiGeoS" shortcut on the desktop
rem  and in the Start menu. Run it again after an update of the app folder.
rem ===========================================================================
cd /d "%~dp0"
set "APPDIR=%~dp0"
echo.
echo  OptiGeoS set-up
echo  ===============
echo.

rem --- 1. find Python ------------------------------------------------------
set "PY="
py -3.13 -c "import sys" >nul 2>nul && set "PY=py -3.13"
if not defined PY py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY goto :nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 goto :oldpython
echo  Python found:
%PY% --version
echo.

rem --- 2. Python environment in .venv --------------------------------------
if exist ".venv\Scripts\python.exe" goto :haveenv
echo  Creating the Python environment in .venv ...
%PY% -m venv .venv
if errorlevel 1 goto :fail
:haveenv
set "VPY=%APPDIR%.venv\Scripts\python.exe"

rem --- 3. packages ---------------------------------------------------------
echo  Installing the packages. This takes a few minutes ...
"%VPY%" -m pip install --upgrade pip --disable-pip-version-check -q
"%VPY%" -m pip install -r requirements-lock.txt --disable-pip-version-check
if not errorlevel 1 goto :pkgok
echo.
echo  The tested versions are not available for this Python; installing newer ones ...
"%VPY%" -m pip install -r requirements.txt python-docx --disable-pip-version-check
if errorlevel 1 goto :fail
:pkgok
echo.
echo  Installing the optional package numba ...
"%VPY%" -m pip install numba==0.66.0 --disable-pip-version-check -q
if errorlevel 1 "%VPY%" -m pip install numba --disable-pip-version-check -q
if errorlevel 1 echo  Note: an optional package could not be installed. The app works without it.

rem --- 4. icon and shortcuts -----------------------------------------------
if defined OPTIGEOS_NO_SHORTCUTS goto :done
echo.
echo  Creating the shortcuts ...
"%VPY%" -B scripts\make_icon.py "%APPDIR%optigeos.ico" >nul 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$app = $env:APPDIR; $sh = New-Object -ComObject WScript.Shell;" ^
  "$dirs = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'));" ^
  "foreach ($d in $dirs) { $l = $sh.CreateShortcut((Join-Path $d 'OptiGeoS.lnk'));" ^
  "  $l.TargetPath = (Join-Path $app '.venv\Scripts\pythonw.exe'); $l.Arguments = 'main.py';" ^
  "  $l.WorkingDirectory = $app; $l.Description = 'OptiGeoS BHE Planning Tool';" ^
  "  $ico = Join-Path $app 'optigeos.ico'; if (Test-Path $ico) { $l.IconLocation = $ico };" ^
  "  $l.Save() }"
if errorlevel 1 echo  Note: the shortcuts could not be created. Start the app with start_optigeos.bat.

:done
echo.
echo  Done. Start OptiGeoS with the "OptiGeoS" shortcut on the desktop
echo  or in the Start menu (or with start_optigeos.bat in this folder).
echo.
if not defined OPTIGEOS_NO_PAUSE pause
exit /b 0

:nopython
echo  Python was not found.
echo  Install Python 3.13 from https://www.python.org/downloads/
echo  and tick "Add python.exe to PATH" in the installer. Then run this file again.
echo.
if not defined OPTIGEOS_NO_PAUSE pause
exit /b 1

:oldpython
echo  This Python is too old. OptiGeoS needs Python 3.11 or newer:
%PY% --version
echo  Install Python 3.13 from https://www.python.org/downloads/ and run this file again.
echo.
if not defined OPTIGEOS_NO_PAUSE pause
exit /b 1

:fail
echo.
echo  The set-up stopped with an error (see the messages above).
echo  Check the internet connection and run this file again.
echo.
if not defined OPTIGEOS_NO_PAUSE pause
exit /b 1
