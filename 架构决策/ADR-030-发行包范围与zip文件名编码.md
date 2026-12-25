# ADR-030 发行包范围、排除项与 zip 文件名编码

**状态**：已采纳　**日期**：2026-12-26

## 背景

`tools/release/make-update-package.js` 生成两种发行包。上架前审查时发现三个问题：

1. 完整包直接从项目根压缩，把 20 个 `.pyc` 和 `bin/llama/.mimosa/` 一并打了进去。Python 缓存里记录着打包机的本地路径。
2. bsdtar 默认按系统码页写 zip 里的文件名，而且不置 UTF-8 标志位：在中文系统上 `启动.bat` 以 GBK 存储，到其他语言的系统上解压就是乱码。脚本原来的注释声称已经置位，那是错的。
3. README 用的截图在 `image/` 下，只服务于 GitHub 页面，不应该进发行包。

## 决策

### 入包范围

- **更新包** `taguya-update-<版本>.zip`：`server/`、`web/`、`scripts/` 三个目录，加上根文件 `VERSION`、`requirements.txt`、`constraints-cu130.txt`、`install.bat`、`启动.bat`、`README.md`、`LICENSE`。解压后与项目根对齐，直接覆盖即可升级。
- **完整包** `taguya-full-<版本>.zip`：更新包的范围，再加上 `bin/`（llama.cpp 运行时）。
- **绝不入包**：`venv/`、`models/`（体积大，而且超过单附件上限，改由脚本下载）、`data/`（用户数据）、`tools/`、`架构决策/`、`dist/`、`image/`、`开发说明.md`。

### 排除项

- 两个包共用同一份排除清单：`__pycache__`、`*.pyc`、`*.pyo`、`.mimosa`、`.DS_Store`、`Thumbs.db`。
- 更新包经暂存区逐文件收集，完整包直接从项目根压缩，两边用同一份清单生成过滤条件。

### zip 文件名编码

- 调用 bsdtar 时固定加 `--options hdrcharset=UTF-8`，文件名按 UTF-8 写入并置标志位。

### 其他约定

- tar 的路径写死为 `C:\Windows\System32\tar.exe`，不从环境变量取：`SystemRoot` 可以被篡改，等于把打包交给来路不明的程序。系统不在 C 盘时，打包前明确报错。
- 产物路径和暂存路径都做越界检查；版本号只允许字母数字和 `. _ -`，杜绝把 `../` 之类写进 zip 名。
- `version.json` 随更新包一起作为 Release 附件，记录版本号、下载直链和 zip 的 SHA-256。
- 包内 README 里指向 `文件结构.md`、`架构决策/`、`开发说明.md` 和 `image/` 的链接是死链。这些文件按约定不入包，属于已知且可接受的情况。

## 限制

- 打包脚本只在维护者的 Windows 机器上运行，依赖系统自带的 bsdtar。
- `models/` 约 3 GB，超过 GitHub Release 单附件 2 GB 的上限，所以永远不随完整包分发。

## 验证

- 用 Python 的 `zipfile` 重新打开两个包核对：条目名的 UTF-8 标志已置位（`启动.bat` 能正确读出），没有 `.pyc`、`__pycache__`、`.mimosa`。
- 0.1.0 的产物：更新包 36 个文件，完整包 37.8 MB。
