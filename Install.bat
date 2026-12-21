@echo off
cd /d "%~dp0app"
where py >nul 2>nul
if %errorlevel%==0 (py -3 install.py --launch) else (python install.py --launch)
if errorlevel 1 (
  echo.
  echo Could not install. Install Python 3.9 or newer from python.org, tick "Add Python to PATH", then try again.
)
echo.
pause
