# ADR-027 开源发布、项目定名 Taguya 与仓库约定

**状态**：已采纳　**日期**：2026-12-26

## 背景

工具要上架 GitHub 开源，发布前有三件事要定：

- **名字**：原名「打标器」只是功能描述，搜索时会被大量同名项目淹没。「Tag + 常见英文单词」的组合在 GitHub 上基本都被占用，带日语感的自造词是空白（Taguya 在 GitHub 上只有 1 个无关仓库，网上没有同名软件）。
- **README 的读者**：原 README 面向开发者，满是里程碑编号和 ADR 编号，普通用户的反馈是「说得很模糊」。
- **仓库内容**：需要明确哪些东西进 git、哪些只在本地；还要处理 bat 的换行——ADR-008 要求 bat 保持 GBK + CRLF，而 git 的 autocrlf 会在检出时改写换行。

## 决策

### 定名

- 产品名 **Taguya · 标签屋**（取自日语「タグ屋」，意为标签铺子）；仓库 `WLDFC/taguya`；GitHub 上的简介保留「打标器」一词，因为这是用户实际会搜的词。
- 改名范围只限用户可见的显示文本：README、`web/index.html` 的标题与品牌、`启动.bat` / `install.bat` 的窗口标题、发版面板、FastAPI 的 `title`、发行包文件名（`taguya-update-<版本>.zip` / `taguya-full-<版本>.zip`）。
- 代码内部的标识符（`tagger_onnx.py`、`TAGGER_*` 环境变量等）不改，避免无意义的大面积改动。

### README 的读者与结构

- README 面向不懂代码的画师和训练者：它是什么 → 环境要求 → 安装 4 步 → 三分钟上手 → 各页签用法 → 文件位置 → 快捷键 → 常见问题 → 更新与卸载 → 许可证。首页不出现里程碑编号和 ADR 编号。
- 开发者信息（目录结构、自检命令、CUDA 说明）放在 `开发说明.md`，README 的「更多文档」里留链接（见 ADR-031）。

### 仓库约定

- **进 git**：源码（`server/`、`web/`、`scripts/`）、启动与安装脚本、文档（`README.md`、`开发说明.md`、`文件结构.md`、`架构决策/`）、`LICENSE`、`image/`（README 用的 3 张 WebP 截图）。
- **不进 git**：`venv/`、`models/`、`data/`、`bin/`（llama.cpp 运行时，随完整包分发）、`dist/`、`.screenshots/`（截图原图）、`.mimosa/`、`.zcode/`。
- `.gitattributes` 声明 `*.bat -text`：禁止 git 对 bat 做任何换行转换，保证任何 clone 配置下拿到的都是原始字节。
- 截图转成 WebP（最大宽度 1900、质量 80，3 张共约 320 KB），避免 GitHub 上加载过慢；截图只服务于 README，不进发行包。

## 限制

- 中文副名「标签屋」没有在 B 站、小红书等平台查重。
- README 里的截图能看到维护者的本地路径和数据集缩略图，介意的话需要换图。
- git 源码不含 `bin/llama/`，克隆后要用 LLM 功能的用户得自行放入（README 已说明）。

## 验证

- 逐个核对 bat 编码（GBK + CRLF）和脚本语法；重新打包并检查 zip 条目名与数量。
- `WLDFC/taguya` 公开仓库创建并推送成功。
