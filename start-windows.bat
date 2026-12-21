@echo off
rem One Acre: double-click to set it up (the first time) and open the home screen.
cd /d "%~dp0"
title One Acre (close this window to stop the home screen)

py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if not errorlevel 1 (
    py -3 start.py
    exit /b
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if not errorlevel 1 (
    python start.py
    exit /b
)

echo One Acre needs Python 3.12 or newer, and it isn't on this computer yet.
echo.
where winget >nul 2>nul
if errorlevel 1 goto manual
set /p ANSWER=Install Python 3.12 now with Windows' package manager (winget)? Type Y and press Enter: 
if /i not "%ANSWER%"=="Y" goto manual
winget install -e --id Python.Python.3.12
echo.
echo When Python has finished installing, close this window and double-click start-windows.bat again.
pause
exit /b

:manual
echo Get Python from https://www.python.org/downloads/
echo (in the installer, tick "Add python.exe to PATH"), then double-click start-windows.bat again.
pause
