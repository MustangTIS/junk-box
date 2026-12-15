@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "favicon.py" (
    echo [ERROR] favicon.py が見つかりません: "%~dp0favicon.py"
    pause
    exit /b 1
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 "favicon.py"
) else (
    python "favicon.py"
)

echo.
echo [INFO] 終了コード: %errorlevel%
pause