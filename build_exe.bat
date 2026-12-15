@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Please create .venv and install pywebview first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo Installing PyInstaller...
    ".venv\Scripts\pip.exe" install "pyinstaller>=6.0"
)
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onedir --windowed --name "TokenPrism" --icon "web\icon.ico" --add-data "web;web" main.py
echo.
echo Build finished: dist\TokenPrism\TokenPrism.exe
pause
