@echo off
rem 首次安装：准备 Python、创建运行环境、安装全部依赖。可重复双击，已完成的步骤会自动跳过。
rem 约定：本文件必须保持 GBK + CRLF 编码，禁用 chcp（见 架构决策/ADR-008）。
cd /d "%~dp0"
title Taguya - 环境安装

if exist "venv\Scripts\python.exe" goto :install_deps

rem 运行环境还不存在：先找到 Python 3.11 64 位。电脑上已有合规格的就不再安装，没有才自动安装。
call "%~dp0scripts\bootstrap_python.bat"
if errorlevel 1 goto :python_failed
echo [安装] 正在创建虚拟环境...
"%BOOTSTRAP_PY%" -m venv venv
if errorlevel 1 goto :venv_failed

:install_deps
echo [安装] 正在安装依赖，首次需下载约 2 GB，请耐心等待...
venv\Scripts\python.exe -E -s -B scripts\install_torch.py
if errorlevel 1 goto :deps_failed

if exist "web\vendor\vue.global.prod.js" goto :done
echo [安装] 下载前端框架到本地...
if not exist "web\vendor" mkdir "web\vendor"
curl -fsSL -o "web\vendor\vue.global.prod.js" "https://registry.npmmirror.com/vue/3.5.13/files/dist/vue.global.prod.js"
if exist "web\vendor\vue.global.prod.js" goto :done
echo [警告] 前端框架下载失败，页面将无法打开。请检查网络后重新双击本文件。

:done
echo.
echo [完成] 环境安装完毕。以后双击 启动.bat 即可使用。
echo        首次使用还需下载打标模型：
echo        venv\Scripts\python.exe scripts\download_model.py
pause
exit /b 0

:python_failed
echo [错误] 未能准备好 Python 3.11 64 位。请按上方提示处理后，重新双击本文件
pause
exit /b 1

:venv_failed
echo [错误] 虚拟环境创建失败。请查看上方输出后重试，或手动安装 Python 3.11 64 位 再试
pause
exit /b 1

:deps_failed
echo [错误] 环境安装或验证失败，请查看上方输出
pause
exit /b 1
