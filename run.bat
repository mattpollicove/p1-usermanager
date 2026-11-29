@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 (
    echo Error: Could not change to the application directory.
    exit /b 1
)

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    if exist "%~dp0.venv" (
        echo Error: .venv exists but does not contain Scripts\python.exe.
        echo Repair or rename the environment and try again.
        exit /b 1
    )
    echo Creating virtual environment...
    py -3.14 --version >nul 2>&1
    if not errorlevel 1 (
        py -3.14 -m venv "%~dp0.venv"
    ) else (
        python -m venv "%~dp0.venv"
    )
    if errorlevel 1 (
        echo Error: Could not create the virtual environment. Install Python and try again.
        exit /b 1
    )
)

echo Checking requirements...
"%PYTHON%" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 (
    echo Error: Could not install application requirements.
    exit /b 1
)

echo Starting PingOne User Manager...
"%PYTHON%" "%~dp0app.py"
exit /b %errorlevel%
