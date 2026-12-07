@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "indexnow.py" (
    echo [ERROR] indexnow.py が見つかりません: "%~dp0indexnow.py"
    pause
    exit /b 1
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 "OGP.py"
) else (
    python "OGP.py"
)

echo.
echo [INFO] 終了コード: %errorlevel%
pause