@echo off
cd /d "%~dp0app"
where py >nul 2>nul
if %errorlevel%==0 (py -3 start.py) else (python start.py)
if errorlevel 1 (
  echo.
  echo Could not start. Install Python 3.9 or newer from python.org, tick "Add Python to PATH", then try again.
  pause
)
