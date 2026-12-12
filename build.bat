@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo 未找到 .venv，请先按 README 创建虚拟环境。
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller WordMem.spec --noconfirm
if errorlevel 1 pause
