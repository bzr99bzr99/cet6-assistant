@echo off
setlocal
cd /d "%~dp0"
chcp 936 >nul
set "APP=dist\六级助手\六级助手.exe"
set "DATA=dist\六级助手\六级助手数据\wordmem.db"
if exist "%APP%" (
    if exist "%DATA%" (
        start "" "%APP%"
    ) else (
        start "" "%APP%"
    )
    exit /b 0
)
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" run.py
    exit /b 0
)
echo 未找到可运行的程序。
echo 请先按 README 安装依赖，或运行 build.bat 打包。
pause
