@echo off
setlocal
echo ============================================
echo  Building Financial Telemetry Widget (.exe)
echo ============================================

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    pause
    exit /b 1
)

if not exist venv (
    echo [1/3] Creating virtual environment...
    python -m venv venv
)

call venv\Scripts\activate.bat
echo [2/3] Installing dependencies...
python -m pip install --upgrade pip --quiet
python -m pip install -r requirements.txt --quiet

echo [3/3] Packaging standalone Windows executable...
pyinstaller --noconfirm --onefile --windowed ^
    --name "FinancialTelemetryWidget" ^
    --add-data "config.json;." ^
    --hidden-import "websockets" ^
    main.py

if errorlevel 1 (
    echo [ERROR] Build failed.
    pause
    exit /b 1
)

copy /Y config.json dist\config.json >nul
echo.
echo [SUCCESS] Built dist\FinancialTelemetryWidget.exe
echo Run dist\FinancialTelemetryWidget.exe to launch the widget.
pause
