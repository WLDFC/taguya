# ADR-026 GGUF 外部模型路径、下拉加载与启动参数

**状态**：已采纳　**日期**：2026-12-19

## 背景

用户的 GGUF 模型常放在项目目录之外（如 LM Studio 的模型目录），原实现只扫描 `models/gguf/`（ADR-020）。同时：

- 模型管理里每个模型一行「加载」按钮，模型多时占空间且不方便；
- 用户希望像 LM Studio 一样调整 GPU 卸载层数与 CPU 线程数，但原先 `-ngl` 固定 99；
- 上下文长度原先只能在启动请求里传，新增的启动参数也需要持久化并在下次加载生效。

## 决策

### 额外模型路径

- `config.json` 的 `gguf.extra_paths` 保存额外路径列表，支持：
  - 文件夹：内部子文件夹 = 模型（与 `models/gguf/` 相同布局），或直接平铺 `.gguf`；
  - 单个 `.gguf` 文件：作为模型条目；同目录文件名含 `mmproj` 的 GGUF 自动配对该模型。
- `LLAMA.list_models()` 合并本地与额外路径；重名自动加序号避免互相遮蔽；无效/不可访问路径跳过不影响其他模型；外部条目带 `external` 标记，`mmproj` 配对后带 `mmproj` 标记。
- 新增 `POST /api/gguf/paths`（添加，校验路径存在/含 .gguf）、`POST /api/gguf/paths/remove`（移除，不删除磁盘文件）、`POST /api/gguf/paths/pick`：
  - `pick` 启动 `-STA` 的 PowerShell 子进程，调用 `System.Windows.Forms.FolderBrowserDialog`（TopMost）；选择结果先写临时文件再以 UTF-8 读回，避免中文路径乱码；取消返回空串。
- 前端模型管理提供路径输入框 +「选择文件夹…」按钮 + 额外路径列表与移除按钮。

### 下拉框加载模型

- GGUF 模型列表改为下拉框 +「加载模型」按钮：选项显示模型名及「（含视觉）/（外部）」；下方显示选中模型的完整路径与标签；状态刷新时自动选中正在运行或第一个可用模型；加载中/已加载时按钮显示对应状态；已加载时切换其他模型提示先停止 llama-server。

### 启动参数

- `config.json` 的 `gguf` 增加：
  - `n_gpu_layers`（默认 99）：映射为 `llama-server -ngl <值>`；99 表示全部卸载到 GPU，0 表示纯 CPU；
  - `threads`（默认 0）：大于 0 时附加 `-t <值>`，0 表示使用 llama.cpp 自动线程数；
  - `ctx` 仍映射 `-c`。
- `POST /api/gguf/start` 扩展接收并校验 `ctx`（512~131072）、`n_gpu_layers`（0~999）、`threads`（0~64），写入配置后由 `LLAMA._spawn()` 读取；修改后需停止并重新加载模型生效。
- `GET /api/gguf/status` 返回当前 `n_gpu_layers`、`threads`，供界面核对。

## 限制

- 文件夹选择框只支持 Windows（依赖 PowerShell WinForms）；非 Windows 环境需手动输入路径。
- 额外路径只扫描一层（目录的直接子文件夹或直接平铺 `.gguf`），不递归更深层级。
- 添加路径只做扫描校验，不会复制或移动模型文件；移除路径不会删除磁盘文件。
- 显存不足时降低 `n_gpu_layers` 可避免加载失败，但被放到 CPU 的层会显著拖慢生成；全 GPU 时调高 CPU 线程数收益很小。
- 当前只给 GGUF 模型加了额外路径；HF caption 模型仍只扫描 `models/hf/`。

## 验证

- 路径扫描测试：子文件夹布局、mmproj 配对、分片模型选首片、平铺布局、单文件路径、重名加序号、无效路径跳过、添加去重与非法输入拒绝、移除均通过。
- 系统文件夹选择：取消返回空串、中文路径临时文件 UTF-8 读回、PowerShell 脚本语法校验通过（真实弹窗点击未自动化执行）。
- 启动参数：默认值与状态接口返回（99 / 0）、`-ngl`/`-t` 参数拼装、配置加载与保存通过检查。
- 前端 `app.js` 语法、HTML div 配对通过。
