@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Please create .venv and install pywebview first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo Installing PyInstaller...
    where uv >nul 2>&1
    if not errorlevel 1 (
        uv pip install --python ".venv\Scripts\python.exe" "pyinstaller>=6.0"
    ) else (
        ".venv\Scripts\python.exe" -m ensurepip --upgrade >nul 2>&1
        ".venv\Scripts\python.exe" -m pip install "pyinstaller>=6.0"
    )
    if errorlevel 1 (
        echo [ERROR] Failed to install PyInstaller.
        pause
        exit /b 1
    )
)
".venv\Scripts\python.exe" build.py
if errorlevel 1 (
    echo [ERROR] Build failed.
    pause
    exit /b 1
)
if not exist "dist\TokenPrism\TokenPrism.exe" (
    echo [ERROR] Build failed: dist\TokenPrism\TokenPrism.exe not found.
    pause
    exit /b 1
)
echo.
echo Build finished: dist\TokenPrism\TokenPrism.exe
pause
