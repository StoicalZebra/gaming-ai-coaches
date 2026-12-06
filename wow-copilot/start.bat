@echo off
setlocal
cd /d "%~dp0"

set "PY_CMD="
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 --version >nul 2>nul
    if %errorlevel%==0 set "PY_CMD=py -3"
)
if "%PY_CMD%"=="" (
    where python >nul 2>nul
    if %errorlevel%==0 (
        python --version >nul 2>nul
        if %errorlevel%==0 set "PY_CMD=python"
    )
)

if "%PY_CMD%"=="" (
    echo.
    echo  ============================================================
    echo   Python 3 is required to run WoW AI Co-Pilot.
    echo   Install it free from the Microsoft Store ("Python 3.12")
    echo   or https://www.python.org/downloads/
    echo   (Check "Add Python to PATH" during install!)
    echo  ============================================================
    echo.
    pause
    exit /b 1
)

set "PORT=8765"
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
        if /i "%%A"=="PORT" set "PORT=%%B"
    )
)

echo.
echo  Starting WoW AI Co-Pilot on http://127.0.0.1:%PORT% ...
echo  Close this window (or press Ctrl+C) when you're done playing.
echo.

start "" /b cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:%PORT%"
%PY_CMD% server.py

echo.
pause
