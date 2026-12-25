# ADR-029 install.bat 自动检测并按需安装 Python

**状态**：已采纳　**日期**：2026-12-26

## 背景

开源后面向的是不懂代码的用户。原来的 `install.bat` 要求用户自己装好 Python 3.11（64 位）并加入 PATH，这是上手时最大的一道门槛。但用户的机器上可能已经有别的 Python，不能破坏。

## 决策

新增 `scripts/bootstrap_python.bat`，由 `install.bat` 在找不到 `venv\Scripts\python.exe` 时调用，负责找出或装好 Python，然后继续原有流程。

### 检测优先，有则复用

- 依次尝试：py 启动器（`py -3.11-64`）→ PATH → 注册表 → 默认安装目录。
- 每个候选都交给 `scripts\install_torch.py --check-python` 校验，必须是 3.11 且为 64 位才算合格。任何一步找到合格的就复用，**不重复安装**。
- 找到后把解释器路径写入 `BOOTSTRAP_PY`，交给 `install.bat` 创建 venv。工具始终用自己的 venv，不改动用户已有的 Python。

### 没有才安装

- 固定版本 **Python 3.11.9**，官方安装包的 SHA-256 写死在脚本里（`5ee42c4e…f5fdde`）。python.org 不提供这个版本的哈希文件，该值已与官方 `.sigstore` 清单交叉核对，两个镜像上的副本与之逐字节一致。
- 下载源依次为 python.org → npmmirror → huaweicloud，前一个不可用才换下一个。下载用 curl（`--ssl-no-revoke --retry 3`），失败时回退到 PowerShell。
- 用 `certutil` 计算哈希，与写死的值比对，不符即判失败。
- 以 `/passive InstallAllUsers=0 PrependPath=1 Include_test=0` 运行安装包：只显示进度不提问、只装给当前用户（因此不需要管理员权限）、加入 PATH、不装测试套件。
- 安装包缓存在 `%TEMP%\tagger-python-bootstrap`，重复运行不重复下载。
- 任何一步失败，都在窗口里列出手动安装的步骤，并打开官方下载页。
- `--check-download` 是自检模式：只下载并校验，不安装任何东西。

### 明确不做

- **不**在安装器里下载打标模型。后续计划在前端做一个「模型下载」页面，让用户自己选模型，模型下载到那时统一过去。在此之前仍由 README 安装第 3 步的命令（`scripts\download_model.py`）完成。

## 限制

- **真实的安装路径没有实测过**：「本机没有 Python → 运行官方安装包」这一条只在沙箱里验证到下载和校验，没有在干净系统上跑过安装包（在开发机上运行会重新注册现有的 Python）。发布 Release 之前应该在虚拟机或 Windows Sandbox 里走一遍。
- 只支持 Windows。检测依赖 py 启动器、注册表和几个默认目录，绿色版或非常规路径的 Python 可能找不到；这时会走安装流程另装一份，不破坏原有文件。
- 已知但未处理：`scripts\install_torch.py` 在每次重跑 `install.bat` 时都会重新下载 PyTorch 的 wheel（约 1.86 GB），即使依赖已经装好。

## 验证

- 沙箱内验证通过：检测顺序、注册表解析、带空格和括号的路径、三个来源的下载与哈希校验、哈希不符时的拒绝、失败提示，以及 `install.bat` 的流程直到建好 venv。
- `scripts\bootstrap_python.bat --check-download` 自检通过。
- `bootstrap_python.bat` 为 GBK + CRLF（ADR-008）；`.gitattributes` 保证 git 不改写它的换行（ADR-027）。
