@echo off
title GymOS - Gym Management System
cd /d "%~dp0"
echo ==========================================
echo       GymOS - Gym Management System
echo ==========================================
echo.
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" app.py
) else (
    py -3 app.py
)
if errorlevel 1 (
    echo.
    echo GymOS could not start. Check that Python and requirements are installed.
    echo If needed, run: py -3 -m pip install -r requirements.txt
    pause
)
