@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PY=python"
where py >nul 2>&1 && set "PY=py -3"

%PY% "meta-duplication.py"
if errorlevel 1 pause
endlocal