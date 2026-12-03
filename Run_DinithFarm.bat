@echo off
rem Dinith Farm - daily launcher: starts the app with pythonw.exe (no black console window stays open).
cd /d "%~dp0"
if not exist "%~dp0venv\Scripts\pythonw.exe" (
    echo Dinith Farm is not installed on this PC yet.
    echo Double-click Setup_and_Install.bat first.
    pause
    exit /b 1
)
call "%~dp0venv\Scripts\activate.bat"
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0main.py"
exit /b 0
