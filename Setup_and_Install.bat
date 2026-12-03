@echo off
setlocal EnableExtensions
title Dinith Farm - Setup and Install
cd /d "%~dp0"
set "APPDIR=%~dp0"
if "%APPDIR:~-1%"=="\" set "APPDIR=%APPDIR:~0,-1%"

echo ================================================================
echo    Dinith Farm - Meat Distribution  :  Setup and Install
echo ================================================================
echo  App folder: %APPDIR%
echo.

rem ---------------------------------------------------------------
rem 0. The app keeps its database, backups and reports in this folder,
rem    so the folder must be writable (not under "Program Files").
rem ---------------------------------------------------------------
echo ok> "%APPDIR%\.setup_write_test" 2>nul
if not exist "%APPDIR%\.setup_write_test" (
    echo [X] This folder is write-protected by Windows.
    echo     Move the whole folder to C:\DinithFarmApp and run this file again.
    goto :fail
)
del "%APPDIR%\.setup_write_test" >nul 2>nul

rem ---------------------------------------------------------------
rem 1. Python 3.10 or newer (with tkinter). Install it with winget if missing.
rem ---------------------------------------------------------------
echo [1/5] Looking for Python 3 ...
call :find_python
if defined PY goto :have_python

echo       Python 3 was not found. Installing Python 3.12 with winget (needs internet) ...
where winget >nul 2>nul
if errorlevel 1 goto :no_python
winget install -e --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements --override "/quiet InstallAllUsers=1 PrependPath=1 Include_launcher=1 Include_tcltk=1 Include_pip=1"
call :find_python
if defined PY goto :have_python
echo       Trying a per-user install instead ...
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements --override "/quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_tcltk=1 Include_pip=1"
call :find_python
if defined PY goto :have_python
goto :no_python

:have_python
echo       Using: %PY%
echo.

rem ---------------------------------------------------------------
rem 2. Private virtual environment (venv) inside the app folder
rem ---------------------------------------------------------------
echo [2/5] Preparing the virtual environment (venv) ...
if exist "%APPDIR%\venv\Scripts\python.exe" (
    "%APPDIR%\venv\Scripts\python.exe" -c "import tkinter" >nul 2>nul
    if errorlevel 1 (
        echo       The old venv is broken - rebuilding it ...
        rmdir /s /q "%APPDIR%\venv"
    )
)
if not exist "%APPDIR%\venv\Scripts\python.exe" (
    "%PY%" -m venv "%APPDIR%\venv"
    if errorlevel 1 (
        echo [X] Could not create the virtual environment.
        goto :fail
    )
)
echo       venv ready.
echo.

rem ---------------------------------------------------------------
rem 3. pip + the app's libraries
rem ---------------------------------------------------------------
echo [3/5] Installing the app's libraries (needs internet) ...
"%APPDIR%\venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check
"%APPDIR%\venv\Scripts\python.exe" -m pip install -r "%APPDIR%\requirements.txt" --disable-pip-version-check
if errorlevel 1 (
    echo [X] Installing the libraries failed. Check the internet connection and run this file again.
    goto :fail
)
echo.

rem ---------------------------------------------------------------
rem 4. Database: created empty (banks, categories, job positions, SES-001, admin/1234)
rem    on a new PC; an existing dinith_farm.db is kept and only upgraded.
rem ---------------------------------------------------------------
echo [4/5] Preparing the database ...
"%APPDIR%\venv\Scripts\python.exe" -c "import database as d; import os; new = not os.path.exists(d.DB_PATH); d.init_db(); print('      ' + ('New empty database created: ' if new else 'Existing database kept and checked: ') + d.DB_PATH)"
if errorlevel 1 (
    echo [X] The database could not be prepared.
    goto :fail
)
echo.

rem ---------------------------------------------------------------
rem 5. Desktop shortcut "Dinith Farm Distribution" -> Run_DinithFarm.bat
rem ---------------------------------------------------------------
echo [5/5] Creating the Desktop shortcut ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Dinith Farm Distribution.lnk')); $s.TargetPath='%APPDIR%\Run_DinithFarm.bat'; $s.WorkingDirectory='%APPDIR%'; $s.WindowStyle=7; $s.Description='Dinith Farm - Meat Distribution'; if (Test-Path '%APPDIR%\dinith_farm.ico') { $s.IconLocation='%APPDIR%\dinith_farm.ico,0' }; $s.Save()"
if errorlevel 1 (
    echo       Could not create the shortcut - start the app with Run_DinithFarm.bat instead.
) else (
    echo       Shortcut "Dinith Farm Distribution" is on your Desktop.
)

echo.
echo ================================================================
echo    Setup complete!
echo    Start the app from the Desktop shortcut "Dinith Farm Distribution".
echo    First login:  username  admin   password  1234
echo    (change it in Settings - Account and Backup)
echo ================================================================
echo.
pause
exit /b 0

rem ===============================================================
:find_python
set "PY="
call :try_py py -3.12
if defined PY exit /b 0
call :try_py py -3
if defined PY exit /b 0
for %%V in (313 312 311 310) do (
    if not defined PY call :try_py "%ProgramFiles%\Python%%V\python.exe"
    if not defined PY call :try_py "%LocalAppData%\Programs\Python\Python%%V\python.exe"
)
if defined PY exit /b 0
call :try_py python
exit /b 0

:try_py
rem Accept only Python 3.10+ that has tkinter; remember its full path.
%* -c "import sys, tkinter; assert sys.version_info >= (3, 10); print(sys.executable)" > "%TEMP%\dinithfarm_py.txt" 2>nul
if errorlevel 1 exit /b 1
set /p PY=<"%TEMP%\dinithfarm_py.txt"
del "%TEMP%\dinithfarm_py.txt" >nul 2>nul
exit /b 0

:no_python
echo.
echo [X] Python could not be installed automatically (no internet, or winget is not available).
echo     Please install Python 3.12 yourself:
echo       1. Open https://www.python.org/downloads/windows/
echo       2. Download "Windows installer (64-bit)" for Python 3.12
echo       3. In the installer tick  "Add python.exe to PATH"  and click Install Now
echo     Then double-click Setup_and_Install.bat again.
goto :fail

:fail
echo.
echo Setup did not finish. Fix the problem above and run Setup_and_Install.bat again.
pause
exit /b 1
