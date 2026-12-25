@echo off
cd /d "%~dp0"
title Taguya

if not exist venv\Scripts\python.exe (
    echo 尚未安装环境，请先双击运行 install.bat
    pause
    exit /b 1
)

echo 正在启动 Taguya，浏览器将自动打开 http://127.0.0.1:8765
echo 关闭本窗口即可退出工具。
venv\Scripts\python.exe -m uvicorn server.main:app --host 127.0.0.1 --port 8765
if errorlevel 1 pause
