@echo off
rem OptiGeoS: start the app with a console window (shows error messages).
rem The normal start is the "OptiGeoS" shortcut made by install_windows.bat.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo OptiGeoS is not set up yet. Run install_windows.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" main.py
if errorlevel 1 pause
