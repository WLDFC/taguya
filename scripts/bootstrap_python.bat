@echo off
rem 查找或自动安装 Python 3.11 64 位，供 install.bat 调用。
rem
rem 用法：
rem   call scripts\bootstrap_python.bat                查找；找不到时自动安装
rem   scripts\bootstrap_python.bat --check-download    仅自检：下载安装包并校验，不安装
rem
rem 查找顺序（任何一步找到通过校验的解释器就停止，不会重复安装）：
rem   1. py 启动器登记的 3.11 x64
rem   2. PATH 上的 python
rem   3. 注册表登记的安装路径（覆盖装在自定义目录、没勾 Add to PATH 的情况）
rem   4. 默认安装目录
rem 自动安装：下载官方安装包，校验固定的 SHA-256，再仅安装给当前用户（不需要管理员权限）。
rem
rem 回传的环境变量（供 install.bat 使用）：
rem   BOOTSTRAP_PY   可用的 python.exe 完整路径；失败时为空
rem   BOOTSTRAP_ERR  失败原因；成功时为空
rem 退出码：0 成功，1 失败。
rem
rem 约定：本文件必须保持 GBK + CRLF 编码，禁用 chcp（见 架构决策/ADR-008）。

set "BOOTSTRAP_PY="
set "BOOTSTRAP_ERR="
set "BOOT_SOURCE="
for %%i in ("%~dp0..") do set "BOOT_ROOT=%%~fi"

rem Python 版本与官方安装包。SHA-256 取自 python.org 发布页的 Sigstore 清单，
rem 下面三个来源的文件已核对为逐字节一致。
set "BOOT_VERSION=3.11.9"
set "BOOT_FILE=python-3.11.9-amd64.exe"
set "BOOT_SHA256=5ee42c4eee1e6b4464bb23722f90b45303f79442df63083f05322f1785f5fdde"
rem 下载来源按顺序尝试。只允许 https 的固定来源，不接受外部传入的地址。
set "BOOT_URL_1=https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe"
set "BOOT_URL_2=https://registry.npmmirror.com/-/binary/python/3.11.9/python-3.11.9-amd64.exe"
set "BOOT_URL_3=https://mirrors.huaweicloud.com/python/3.11.9/python-3.11.9-amd64.exe"
set "BOOT_URL_COUNT=3"
set "BOOT_PAGE=https://www.python.org/downloads/release/python-3119/"
set "BOOT_DIR=%TEMP%\tagger-python-bootstrap"
set "BOOT_EXE=%BOOT_DIR%\python-3.11.9-amd64.exe"

if /i "%~1"=="--check-download" goto :check_download

call :find_python
if defined BOOTSTRAP_PY goto :found

echo [安装] 没有找到 Python 3.11 64 位，开始自动安装...
call :download_installer
if errorlevel 1 goto :fail_download
call :run_installer
if errorlevel 1 goto :fail_install
rem 安装完成后重新查找（安装程序会写入注册表和默认目录）
set "BOOT_SOURCE="
call :find_python
if defined BOOTSTRAP_PY goto :found
set "BOOTSTRAP_ERR=安装程序已运行，但仍未找到可用的 Python 3.11 64 位"
goto :fail

:found
echo [安装] 已找到可用的 Python 3.11 64 位，无需重新安装
echo        路径: "%BOOTSTRAP_PY%"
echo        来源: %BOOT_SOURCE%
exit /b 0

rem ---------------- 自检模式：只下载并校验，不安装 ----------------

:check_download
call :download_installer
if errorlevel 1 goto :fail_check
echo [自检通过] 安装包已下载并通过 SHA-256 校验: "%BOOT_EXE%"
exit /b 0

:fail_check
echo [自检失败] 安装包下载或校验未通过，请查看上方输出
exit /b 1

rem ---------------- 查找 ----------------

:find_python
for /f "delims=" %%i in ('py -3.11-64 -E -s -B -c "import sys;print(sys.executable)" 2^>nul') do call :try_python "%%i"
if defined BOOTSTRAP_PY set "BOOT_SOURCE=py 启动器" & goto :eof
for /f "delims=" %%i in ('python -E -s -B -c "import sys;print(sys.executable)" 2^>nul') do call :try_python "%%i"
if defined BOOTSTRAP_PY set "BOOT_SOURCE=PATH" & goto :eof
call :try_registry "HKCU\Software\Python\PythonCore\3.11\InstallPath"
if defined BOOTSTRAP_PY set "BOOT_SOURCE=注册表" & goto :eof
call :try_registry "HKLM\Software\Python\PythonCore\3.11\InstallPath"
if defined BOOTSTRAP_PY set "BOOT_SOURCE=注册表" & goto :eof
call :try_python "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if defined BOOTSTRAP_PY set "BOOT_SOURCE=默认安装目录" & goto :eof
call :try_python "%ProgramFiles%\Python311\python.exe"
if defined BOOTSTRAP_PY set "BOOT_SOURCE=默认安装目录" & goto :eof
exit /b 1

rem 候选解释器必须通过 install_torch.py 的版本校验（CPython 3.11 + win-amd64）才算可用
:try_python
if "%~1"=="" exit /b 1
if not exist "%~1" exit /b 1
"%~1" -E -s -B "%BOOT_ROOT%\scripts\install_torch.py" --check-python >nul 2>&1
if errorlevel 1 exit /b 1
set "BOOTSTRAP_PY=%~1"
exit /b 0

rem 注册表里的 InstallPath 默认值以反斜杠结尾（PEP 514）
:try_registry
for /f "tokens=2,*" %%a in ('reg query "%~1" /ve 2^>nul ^| findstr /i /c:"REG_SZ"') do call :try_python "%%bpython.exe"
exit /b 0

rem ---------------- 下载与校验 ----------------

:download_installer
if not exist "%BOOT_DIR%" mkdir "%BOOT_DIR%"
set /a BOOT_N=0

:download_next
set /a BOOT_N+=1
if %BOOT_N% GTR %BOOT_URL_COUNT% exit /b 1
call set "BOOT_URL=%%BOOT_URL_%BOOT_N%%%"
call :fetch_and_verify
if not errorlevel 1 exit /b 0
if %BOOT_N% LSS %BOOT_URL_COUNT% echo [安装] 该来源不可用，尝试下一个来源...
goto :download_next

:fetch_and_verify
del /f /q "%BOOT_EXE%" 2>nul
if not "%BOOT_URL:~0,8%"=="https://" exit /b 1
echo [安装] 正在下载 Python %BOOT_VERSION% 安装包...
echo        %BOOT_URL%
call :fetch "%BOOT_URL%" "%BOOT_EXE%"
if errorlevel 1 exit /b 1
call :sha256 "%BOOT_EXE%"
if errorlevel 1 exit /b 1
if /i "%BOOT_HASH%"=="%BOOT_SHA256%" exit /b 0
echo [安装] 文件校验和不匹配，放弃该文件
exit /b 1

rem 下载 %1 保存为 %2：先用系统自带的 curl，失败再用 PowerShell。
rem 下载结果是否可信由调用方的 SHA-256 校验决定。
:fetch
if not exist "%~dp2" mkdir "%~dp2"
where curl >nul 2>&1
if not errorlevel 1 (
    curl -f -L --retry 3 --retry-delay 2 --connect-timeout 20 --ssl-no-revoke -o "%~2" "%~1"
    if not errorlevel 1 exit /b 0
)
set "BOOT_URL=%~1"
set "BOOT_OUT=%~2"
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072; Invoke-WebRequest -Uri $env:BOOT_URL -OutFile $env:BOOT_OUT -UseBasicParsing } catch { exit 1 }"
exit /b %errorlevel%

rem 用 certutil 计算 SHA-256；哈希值是输出里唯一一行纯十六进制文本
:sha256
set "BOOT_HASH="
for /f "delims=" %%i in ('certutil -hashfile "%~1" SHA256 2^>nul ^| findstr /r /c:"^[0-9a-fA-F][0-9a-fA-F]*$"') do if not defined BOOT_HASH set "BOOT_HASH=%%i"
if not defined BOOT_HASH exit /b 1
exit /b 0

rem ---------------- 安装 ----------------

rem /passive 只显示进度不提问；InstallAllUsers=0 装给当前用户，因此不需要管理员权限；
rem PrependPath=1 把 Python 加入当前用户的 PATH，方便用户以后自己使用。
:run_installer
echo [安装] 正在安装 Python %BOOT_VERSION% 64 位，仅安装给当前用户，不需要管理员权限...
start "" /wait "%BOOT_EXE%" /passive InstallAllUsers=0 PrependPath=1 Include_test=0
if errorlevel 3010 exit /b 0
if errorlevel 1 exit /b 1
exit /b 0

rem ---------------- 失败 ----------------

:fail_download
set "BOOTSTRAP_ERR=Python 安装包下载失败，或下载的文件未通过校验"
goto :fail

:fail_install
set "BOOTSTRAP_ERR=Python 安装程序运行失败"
goto :fail

:fail
echo.
echo [错误] %BOOTSTRAP_ERR%
echo.
echo 请手动安装 Python 3.11 64 位，然后重新双击 install.bat：
echo    1. 打开下载页: %BOOT_PAGE%
echo    2. 拉到页面底部，下载 Windows installer 64-bit
echo    3. 安装第一步勾选 Add python.exe to PATH
echo    4. 重新双击 install.bat，它会检测到刚装好的 Python 并继续
start "" "%BOOT_PAGE%"
echo 已为你打开下载页面。如果没有自动打开，请把上面的地址复制到浏览器。
exit /b 1
