# Taguya · 标签屋

![Platform](https://img.shields.io/badge/platform-Windows%20x64-0078D6?logo=windows11&logoColor=white)
![Python](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)
![Local](https://img.shields.io/badge/data%20stays%20on%20your%20PC-2EA44F)
![License](https://img.shields.io/badge/license-AGPL--3.0-blue)

> 给 Stable Diffusion / LoRA 训练集批量**打标、翻译、写描述、画检测框**的 Windows 本地小工具。
> 双击启动，在浏览器里操作。图片、模型和生成的标签全部留在你自己的电脑上，不上传、不注册。

![主界面](image/screenshot-main.webp)

## 它能做什么

训练 LoRA 或微调模型之前，每张训练图都要配一份文字说明。几百上千张图靠手写不现实——这个工具把这件事变成几次点击：

| 功能 | 做什么 | 对应页签 |
|---|---|---|
| 🏷️ 自动打标 | 用 WD14 模型识别画面，自动生成 `1girl, long hair, school uniform` 这样的标签，整个文件夹一键处理，写入前可以逐张挑选 | Tagger 打标 |
| 🈶 中文翻译 | 把英文标签翻成中文：只看着理解、替换成中文标签，或生成中英双语标签 | 翻译 |
| 🤖 AI 写描述 | 接入本地视觉大模型（Qwen3-VL 等），为每张图写一句自然语言描述 | LLM |
| 🟥 画检测框 | 手动画框或 YOLO 自动检测，一键导出 YOLO 训练数据集 | YOLO 框 |
| 🧹 整理数据集 | 标签增删改、批量查找替换、按标签筛选、标签频次统计、查重与清理 | 编辑 |

## 环境要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10 / 11，64 位 |
| Python | **3.11（64 位）**。电脑上已有就直接用；没有也不用提前装，`install.bat` 会自动安装 |
| 显卡 | 可选。NVIDIA 显卡（GTX 16 系 / RTX 20 系及更新的型号，驱动版本 ≥ 580）可加速打标与检测；没有也能用，程序自动改用 CPU，速度慢很多 |
| 磁盘 | 10 GB 以上可用空间 |
| 网络 | 只在安装和下载模型时需要 |
| 浏览器 | Chrome / Edge 等现代浏览器 |

LLM 功能使用 Vulkan 运行，不挑显卡品牌，NVIDIA / AMD / Intel 均可（目前只在 NVIDIA 上测试过）。

## 安装

### 第 1 步：下载并解压程序

到 [Releases](https://github.com/WLDFC/taguya/releases/latest) 下载 **`taguya-full-<版本号>.zip`**（约 40 MB），解压到一个固定的位置，例如 `D:\taguya\`。

程序会在自己的文件夹里生成运行环境、模型和配置，所以请放在普通目录（不要放 `C:\Program Files` 这类需要管理员权限的位置），并且以后不要移动。

> Releases 里的另一个包 `taguya-update-<版本号>.zip` 只含程序代码、不含 LLM 引擎，是给老用户升级用的。第一次使用请下 full 包。

<details>
<summary>不用压缩包，想用 git 获取源码？</summary>

```bat
git clone https://github.com/WLDFC/taguya.git
```

源码同样不含 LLM 引擎（<code>bin\llama\</code>），需要 LLM 功能时按下文「LLM 视觉描述」一节自行放入。

</details>

### 第 2 步：双击 install.bat（只需一次）

双击 **`install.bat`**，剩下的交给它：

1. **检查 Python**：电脑上已经有 Python 3.11（64 位）就直接用，不会重复安装。
2. 没有的话，**自动下载并安装** Python 3.11。用的是官方安装包，安装前会校验 SHA-256；只装给当前用户，不需要管理员权限。
3. 创建独立的运行环境，下载全部依赖。其中 PyTorch 约 1.86 GB，请耐心等待。

看到「[完成] 环境安装完毕」就成功了。

- 中途失败（断网、下载超时）：直接再双击一次。运行环境已经建好的话，Python 检测和建环境这两步会自动跳过，没装完的依赖会重新下载。
- 电脑上已经有别的 Python 版本没关系，可以共存。工具用的是自己独立的环境，不会改动你已有的 Python。
- Python 自动安装失败：按窗口里的提示手动安装，见下方。

<details>
<summary>手动安装 Python 3.11（自动安装失败时）</summary>

1. 打开 [Python 3.11.9 下载页](https://www.python.org/downloads/release/python-3119/)，拉到页面底部，下载 **Windows installer (64-bit)**。
2. 安装的第一步务必勾选 **Add python.exe to PATH**。
3. 重新双击 `install.bat`，它会检测到刚装好的 Python 并继续。

</details>

### 第 3 步：下载打标模型（只需一次）

在程序文件夹窗口的地址栏输入 `cmd` 并回车，在弹出的黑色窗口里粘贴这条命令，再回车：

```bat
venv\Scripts\python.exe scripts\download_model.py
```

默认下载 `wd-eva02-large-tagger-v3`（约 1.26 GB，效果最好）。官方源连不上时会自动切换到国内镜像 hf-mirror.com。

<details>
<summary>可选的其他模型 / 不想用命令行？</summary>

| 模型名 | 说明 |
|---|---|
| `wd-eva02-large-tagger-v3` | 默认，效果最好 |
| `wd-v1-4-convnextv2-tagger-v2` | 体积更小、速度更快，配置低的机器可选 |
| `wd-vit-large-tagger-v3`、`wd-swinv2-tagger-v3`、`wd-v1-4-moat-tagger-v2`、`wd-v1-4-vit-tagger-v2` | 其他可选 |

下载指定模型：`venv\Scripts\python.exe scripts\download_model.py wd-v1-4-convnextv2-tagger-v2`

也可以手动下载：在浏览器打开模型页面（[官方](https://huggingface.co/SmilingWolf/wd-eva02-large-tagger-v3) / [国内镜像](https://hf-mirror.com/SmilingWolf/wd-eva02-large-tagger-v3)），下载 `model.onnx` 和 `selected_tags.csv` 两个文件，放进 `models\wd-eva02-large-tagger-v3\` 文件夹。

</details>

### 第 4 步：启动

双击 **`启动.bat`**，浏览器会自动打开 <http://127.0.0.1:8765>。保持那个黑色窗口开着，关闭它就是退出工具。

## 三分钟上手：给整个文件夹自动打标

1. **打开文件夹**：把图片文件夹的路径粘贴到顶部输入框，点「打开」（或从「最近...」里选以前打开过的）。左侧出现缩略图。
2. **切换到右上角的「Tagger 打标」页签**，模型选 `wd-eva02-large-tagger-v3`，阈值保持默认（通用 0.35 / 角色 0.85）。
3. 点 **「批量预览」**，等底部进度条走完。
4. 在弹出的审阅窗口里逐张检查：左边是缩略图，右边是候选标签。不想要的标签点一下就划掉（再点恢复）；满意的图片打勾，也可以直接点「勾选本页」。
5. 点 **「应用所选 N 张」**，完成。

打开图片文件夹看看：每张图旁边多了一个同名的 `.txt`，里面是逗号分隔的英文标签，可以直接用于 kohya-ss 等常见训练工具。

> 熟悉以后可以直接点 **「⚡ 一键打标全部」**：只处理还没打标的图片，跳过审阅直接写入。

**界面布局**：顶栏是文件夹路径、筛选条件和页签；左边是缩略图列表；中间是大图；右边是当前页签的操作面板。批量操作的处理范围，统一在「编辑」页签「批量标签编辑」标题右侧的下拉框里选择。

## 功能详解

### Tagger 打标

| 设置 | 作用 |
|---|---|
| 模型 | 用哪个打标模型。新下载的模型会自动出现在下拉框里 |
| 通用阈值 / 角色阈值 | 越低标签越多。默认 0.35 / 0.85；角色阈值设得高是为了少认错角色 |
| 排除评分标签 | 默认勾选，不写入 `general`、`sensitive` 这类分级标签 |
| 空格替代下划线 | 默认勾选，`long_hair` 写成 `long hair`。训练工具要求下划线时取消勾选 |
| 触发词 | LoRA 的触发词，自动加到每张图标签的开头（或结尾），重复的自动跳过 |

- **改阈值不用重新识别**：每张图的识别分数都有缓存，拖动阈值后重新预览会立刻出结果。
- **三种写入方式**：`仅写入未打标的图片` / `追加到原文末尾（空一行）` / `完全覆盖现有标签`。
- **批量范围**：`当前筛选结果` / `仅未打标` / `全部图片`。配合顶部的标签筛选，可以只处理某一部分图片。
- **「直接批量应用」**：跳过审阅，直接写入。
- **预览结果只保留在本次运行中**：重启工具或刷新页面后需要重新预览。预览之后如果某张图或它的原标签被改动过，这张图会被跳过并提示重新预览。
- **用自己的打标模型**：把 `model.onnx` 和 `selected_tags.csv` 放进 `models\<模型名>\` 即可，支持 WD14 系列和 cl_tagger 这类 ONNX 模型，输入格式会自动识别。

> ⚠️ 批量打标写入**没有备份、无法撤销**。第一次使用建议先拿一个小文件夹试，或者使用「批量预览」。

### 编辑：改标签与批量修改

- **标签编辑**：标签以方块形式显示，点 × 删除，在输入框里回车添加，修改后自动保存（也可按 `Ctrl+S`）。点「复制」复制全部标签。
- **分割方式**（按文件夹记忆）：`逗号分割` 把文件按标签拆开逐个编辑；`整段不分割` 把整个文件当成一段话，适合 LLM 写出来的描述。
- **标注文件格式**（按文件夹记忆）：`同名 TXT`（默认，`图片名.txt`）或 `.caption`（`图片名.caption`）；选 `自动识别` 时，文件夹里有 `.caption` 就优先用它。

**批量标签编辑**（「编辑」页签下半部分）：先在标题右侧的下拉框里选要处理的图片（当前筛选 / 仅未打标 / 选中图片 / 全部图片），再用三个子页签：

| 子页签 | 用途 | 例子 |
|---|---|---|
| 搜索与替换 | 查找并替换文字，支持正则表达式 | 把所有 `blush` 换成 `embarrassed` |
| 移除标签 | 按精确匹配 / 包含文字 / 正则删除标签 | 删掉所有负面标签 |
| 常见标签 | 找出范围内所有图片共有的标签，统一修改、删除或挪到最前面 | 给所有图统一加上触发词 |

其他常用操作：

- **多选**：`Ctrl+点击` 缩略图多选，`Shift+点击` 连续选，然后顶栏点「选中」只看选中的图。
- **按标签筛选**：顶栏筛选框输入标签（逗号分隔），可选「含任一 / 含全部 / 不含 / 正则」。
- **标签统计**：列出文件夹里出现过的所有标签及次数。点一个标签，左边显示包含它的图片；点 × 从所有图片里删掉这个标签（这个操作可以用「撤销上次」恢复）。
- **GGUF 翻译**：「标签编辑」标题右侧的按钮，用本地大模型把当前图的标签翻成中文，显示在标签方块下方。只显示，不改文件。

> ⚠️ 批量编辑**直接写入文件、不备份、无法撤销**（「撤销上次」只对「标签统计」里的 × 删除有效）。范围较大时请先备份文件夹。

![标签统计](image/screenshot-tag-stats.webp)

### 翻译成中文

「翻译」页签有两种用法：

- **「查看当前图翻译」**：只在界面上显示中文（标签方块下方），不改文件。
- **「批量翻译」**：先弹出预览，点「全部应用（写入文件）」才会写入。

两种写入方式：

| 方式 | 写入结果示例 |
|---|---|
| 中文追加到标签后 | `long hair, 长发, smile, 微笑` |
| 替换为中文（自动备份） | `长发, 微笑` |

写入前都会把原标签备份到 `data\backup\<时间戳>\`。

| 引擎 | 需要联网 | 说明 |
|---|---|---|
| 离线词典（推荐） | 否 | 本地查表，瞬间完成。**需要先下载词典，见下** |
| 词典优先 + 微软 / 谷歌回退 | 回退时需要 | 词典里没有的标签交给在线引擎 |
| 微软（Azure Key / 免费通道） | 是 | 要填 Azure 翻译 Key（azure.com 可免费申请）；不填时会尝试免费通道，但该通道已不稳定 |
| 谷歌（在线） | 是 | 不用 Key，但经常被限流，有代理更稳 |

**下载词典**：到 [danbooru-tags-data-zh](https://hf-mirror.com/datasets/ame-la/danbooru-tags-data-zh)（[官方地址](https://huggingface.co/datasets/ame-la/danbooru-tags-data-zh)）下载 CSV 文件（如 `danbooru_general.csv`），放进 `models\dict\`，然后重新启动工具。「翻译」页签标题旁显示「词典 3 万 条」之类的字样就说明生效了。

自己有别的词典也能用：CSV 文件里有 `tag` 和 `zh` 两列即可，文件名不限。词典里查不到的标签（生僻标签、角色名），可以用「GGUF 翻译」或在线回退。

### LLM 视觉描述（可选）

用本地视觉大模型给每张图写一句描述，或者翻译词典里没有的标签。不联网，模型跑在你自己的电脑上。

**需要准备：**

1. **推理引擎**：`taguya-full` 包已自带（`bin\llama\` 文件夹）。如果用的是 git 源码或 update 包，请到 [llama.cpp Releases](https://github.com/ggml-org/llama.cpp/releases) 点最新版本里的 Nightly build，下载 `llama-bXXXX-bin-win-vulkan-x64.zip`，把压缩包里的**全部文件**解压到 `bin\llama\`（不是只要一个 exe）。
2. **视觉模型（GGUF 格式）**：需要一个主模型文件，以及和它配套的 `mmproj` 文件（视觉模块）。两个文件一起放进 `models\gguf\<模型名>\`，文件名示意：

   ```
   models\gguf\我的模型\
   ├─ Qwen3-VL-8B-Q4_K_M.gguf      ← 主模型（文件名不限）
   └─ mmproj-Qwen3-VL-8B-f16.gguf  ← 配套视觉模块（文件名必须含 mmproj）
   ```

   模型放在别的磁盘也可以：在「模型管理」里点「选择文件夹…」直接选中它所在的文件夹，不用复制。

模型哪里找：在 Hugging Face 搜索「模型名 + GGUF」，优先选 llama.cpp 官方账号 [ggml-org](https://huggingface.co/ggml-org) 发布的版本（自带 mmproj）；国内可把地址里的 `huggingface.com` 换成 `hf-mirror.com`。llama.cpp 支持的视觉模型都能用，例如 Qwen3-VL、Qwen2.5-VL、LFM3-VL（本工具在 Qwen3-VL-8B 和 LFM3-VL-2B 上测试过）。**一定要选带 mmproj 的版本**，纯文本模型不能看图。

**使用：**

1. 顶部点「模型管理」，在 GGUF 下拉框里选模型，点「加载模型」。加载过程有进度显示，就绪后会有提示。
2. 切到「LLM」页签，按需修改「描述提示词」，选好「批量写入方式」（含义与打标相同：仅写入未打标图片 / 追加到原文末尾 / 覆盖为描述）。
3. 点「描述当前图」看效果；满意后点「批量描述」。

![LLM 定位](image/screenshot-llm-locate.webp)

| 选项 | 作用 |
|---|---|
| 思考模式（默认开） | 模型先推理再写描述，更细致但更慢 |
| 描述前先生成 bbox（默认开） | 先让模型找出图里的人物、服饰、物品并画出框，再参考它们写描述，方位和细节更准，但慢不少 |
| 保存识别框到 bbox.json（默认关） | 把上一步画的框存成识别框。这些框只是粗略定位，精度有限 |
| 边打标边写入（默认开） | 批量描述时生成一张写一张，跳过预览。关掉则先预览、确认后再应用 |

**速度与显存：**

- 速度参考（RTX 4060 Ti 实测）：2B 模型纯描述约 2 秒一张；开启「描述前先生成 bbox」后，复杂图片可能要 10 秒以上。
- 显存不够或加载失败：在「模型管理」把「GPU 卸载层数」调小（`99` = 全部放显卡，`0` = 全部用 CPU）。
- 想更快：换 Q4 / Q5 量化的小模型，或者关掉「描述前先生成 bbox」。
- 「输出 bbox 定位提示词」旁的 ✎ 可以修改定位用的提示词，留空即恢复内置默认。
- 「模型管理」里还能调整上下文长度（默认 8192）和 CPU 线程数，修改后需要停止并重新加载模型才生效。
- 换模型：先点「停止 llama-server」，再加载另一个。

**GGUF 翻译**：加载任意 GGUF 模型（纯文本模型也可以）后，「编辑」页签的「GGUF 翻译」按钮和「标签统计」页的「翻译」按钮就可以用了，专门对付词典里没有的标签。

**HF 模型（BLIP / Florence-2）**：也可以不用 GGUF。把 Hugging Face 格式的 BLIP 或 Florence-2 模型放进 `models\hf\<名称>\`（需含 `config.json` 和权重文件），在「模型管理」里加载，再到「LLM」页签把「引擎」切到 HF。

### 画框与 YOLO 检测（可选）

给图里的目标画检测框，导出后可以用来训练你自己的目标检测模型。

**手动画框**

1. 切到「YOLO 框」页签，勾选「开启画框模式」。
2. 在「当前类别」下方输入类别名回车添加（如 `head`、`body`），然后在图片上拖拽画框。
3. 点框选中后可以拖动、拉角点缩放；右键换类别；`Del` 删除；方向键微调；滚轮缩放；中键平移。
4. 框自动保存到 `图片名.bbox.json`，不影响标签文件。

**YOLO 自动检测**

1. 下载检测模型（`.pt` 文件）放进 `models\yolo\`，例如：

   ```bat
   curl -L -o models\yolo\yolov8m.pt https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8m.pt
   ```

2. 在「检测模型」里选它，点「检测当前图」看效果；「批量检测」会先预览，确认后再写入。
3. 检测出来的框可以继续手动修正。

> 注意：官方的 `yolov8m.pt` 只认识人、车、猫狗等 80 类真实世界物体，对动漫角色和身体部位效果很差。要检测二次元内容，需要自己训练或使用别人训练好的动漫检测模型（同样放进 `models\yolo\`）。所以更常见的用法是：**手动标注一批 → 导出 → 训练自己的检测模型**。

**导出 YOLO 数据集**

点「导出 YOLO 数据集」，会在图片文件夹里生成：

```
yolo_export\
├─ images\train\    图片（会复制一份）
├─ labels\train\    每张图一个 YOLO 格式的标注 txt
├─ classes.txt      类别列表
└─ dataset.yaml     训练配置
```

可以直接用 ultralytics 训练：

```bat
yolo detect train data=<数据集文件夹>\yolo_export\dataset.yaml model=yolov8m.pt
```

LLM 画的粗框默认不导出（避免影响训练精度），需要时勾选「导出 YOLO 数据集时包含 VL 粗框」。

### 查重与清理

- **「检查重复与损坏」**（「编辑」页签底部）：找出重复、高度相似的图片和已经损坏打不开的图片。相似程度分严格 / 标准 / 宽松三档。每一组重复图里选一张「保留」，或者点「跳过本组」不动它，最后点「删除所选」。
- **「一键删除打标文件」**：删除当前文件夹里所有图片的同名 `.txt` 和 `.caption`（包括空文件），适合打标结果不满意、想推倒重来时用。

> ⚠️ 这两项是**永久删除，不进回收站**，并且会连同图片同名的 `.txt` / `.caption` / `.bbox.json` 一起删。操作前请确认已经备份。

## 文件放在哪里

| 内容 | 位置 | 什么时候需要 |
|---|---|---|
| 打标模型 | `models\<模型名>\`（`model.onnx` + `selected_tags.csv`） | 必需（安装第 3 步下载） |
| 翻译词典 | `models\dict\*.csv` | 使用翻译功能 |
| GGUF 视觉模型 | `models\gguf\<模型名>\`（主模型 + mmproj） | 使用 LLM 功能 |
| YOLO 检测模型 | `models\yolo\*.pt` | 使用 YOLO 检测 |
| HF 模型 | `models\hf\<名称>\` | 可选 |
| LLM 推理引擎 | `bin\llama\`（llama.cpp 全部文件） | 使用 LLM 功能（full 包自带） |

程序生成的文件：

| 文件 | 内容 |
|---|---|
| `图片名.txt` 或 `图片名.caption` | 标签或描述（UTF-8 编码），与图片放在一起 |
| `图片名.bbox.json` | 检测框 |
| `data\config.json` | 设置（阈值、最近打开的文件夹等） |
| `data\cache\` | 缩略图和识别分数缓存，可以删除，下次自动重建 |
| `data\backup\` | 批量翻译写入前的标签备份 |

## 快捷键

| 按键 | 作用 |
|---|---|
| `Ctrl+S` | 保存当前标签 |
| `Ctrl+点击` / `Shift+点击` 缩略图 | 多选 / 连续选 |
| 标签输入框空着时按 `Backspace` | 删除最后一个标签 |
| 画框模式下 `Del` | 删除选中的框 |
| 画框模式下 `Esc` | 取消选中 |
| 画框模式下方向键（按住 `Shift` 步长更大） | 微调选中的框 |

## 常见问题

**没有 NVIDIA 显卡能用吗？**
能。打标和 YOLO 检测会自动改用 CPU，速度慢很多。顶栏最右边的小圆点：绿色 = 显卡加速中，黄色 = 正在用 CPU。

**怎么确认我的显卡能加速？**
在命令行输入 `nvidia-smi`，右上角 `CUDA Version` 显示 13.0 或更高即可。

**打标结果不准，或者标签太多 / 太少？**
调阈值：标签太多就调高「通用阈值」，漏标签就调低；角色名认错就调高「角色阈值」。改阈值不会重新识别，可以放心多试几次。

**为什么标签里的下划线变成了空格？**
默认开启了「空格替代下划线」。训练工具需要下划线的话，在「Tagger 打标」页签取消勾选。

**支持子文件夹吗？**
不支持。一次打开一个文件夹，只读取其中的图片（jpg / jpeg / png / webp / bmp / gif），不包含子文件夹。子文件夹需要分别打开处理。

**点「加载模型」提示找不到 `bin\llama\llama-server.exe`？**
缺少 LLM 引擎。见上文「LLM 视觉描述」里的「推理引擎」部分。

**误操作了能恢复吗？**
只有「批量翻译」在写入前会自动备份到 `data\backup\`。批量打标、批量编辑、清理打标文件、删除图片都**没有备份**。所有危险操作都会先弹出确认框，看清提示再点确认。建议操作前备份整个数据集文件夹。

**我的图片会被上传吗？**
不会。程序只在本机运行，图片不出电脑。唯一会联网的情况是你主动选择了微软或谷歌翻译引擎，这时被翻译的标签文字会发送给对应的服务器。

**浏览器页面不小心关了？**
黑色窗口还开着的话，重新访问 <http://127.0.0.1:8765> 即可。

**双击「启动.bat」后黑窗口报错、浏览器打不开页面？**
多半是 8765 端口被占用（比如工具已经开着一个）。关掉多余的窗口再试。

**双击 `install.bat` 提示「未能准备好 Python 3.11 64 位」？**
Python 自动安装没有成功（断网、下载被拦截等）。按窗口里列出的步骤手动安装 Python 3.11，再重新双击 `install.bat`。

## 更新与卸载

- **更新**：下载新的 `taguya-update-<版本号>.zip`，解压后覆盖到程序文件夹。你的运行环境（`venv`）、模型（`models`）和设置（`data`）不会被覆盖。
- **卸载**：直接删除整个程序文件夹即可。

## 更多文档

- [文件结构.md](文件结构.md)：每个文件是做什么的
- [架构决策/](架构决策/README.md)：关键技术选型的来龙去脉（给想改代码的人）
- 遇到问题或想提建议，请提 [Issue](https://github.com/WLDFC/taguya/issues)

<details>
<summary>开发者信息：目录结构、验证命令、CUDA 说明</summary>

**目录结构**

```
server/   FastAPI 后端
web/      前端（Vue 3，本地引入，无需构建）
scripts/  模型下载、环境安装与验收脚本
models/   模型（不入库）
data/     配置、缓存、备份（不入库）
bin/      llama.cpp 运行时（不入 git，随 full 包分发）
tools/release/  发版工具（仅开发者用，需要 Node.js 18+）
架构决策/  ADR 记录
LICENSE   开源许可证（AGPL-3.0）
.gitattributes  禁止 git 转换 bat 的换行符（bat 必须保持 GBK + CRLF，见 ADR-008）
```

**开发进度**

- [x] M0 骨架：bat 启动 + 图片库 + 标签编辑保存
- [x] M1 ONNX 自动打标（WD14）+ 阈值 + 批量 + 缓存
- [x] M2 画框：Canvas 手动绘制 + YOLO .pt 自动检测 + 导出 YOLO 数据集
- [x] M3 批量编辑增强：正则替换、按标签筛选图片、批量增删、标签统计
- [x] M4 翻译：离线词典 + 微软（Azure / 免费通道）+ 谷歌
- [x] M5 GGUF 视觉描述（llama-server）+ HF caption（BLIP）+ 本地 LLM 翻译 + 模型管理页

**环境自检**

```bat
venv\Scripts\python.exe -m pip check
venv\Scripts\python.exe scripts\check_cuda.py --order wd-first
venv\Scripts\python.exe scripts\check_cuda.py --order torch-first
scripts\bootstrap_python.bat --check-download
```

最后一条只做自检：下载 Python 安装包并校验 SHA-256，不会安装任何东西。

验收脚本（均在隔离环境运行，不改用户数据）：`scripts\check_review.py`（打标审阅）、`scripts\check_batch_edit.py`（批量编辑）、`scripts\check_gguf_progress.py`（GGUF 加载进度）、`scripts\check_tagger.py`（单图打标）。

**为什么固定 CUDA 版本**

环境固定为 `torch 2.14.1+cu130`、`torchvision 0.29.1+cu130`、`onnxruntime-gpu 1.32.0`，安装脚本只接受通过官方 SHA-256 校验的 Windows Python 3.11 wheel。PyTorch 的 wheel 自带 CUDA / cuDNN 运行库，**无需另装 CUDA Toolkit**；打标引擎（ONNX Runtime）复用同一份运行库，与 YOLO 共用。请勿手动删除 `venv` 里的 `torch\lib`。完整记录见 [ADR-013](架构决策/ADR-013-统一CUDA13与空间优化.md)。

</details>

## 致谢

- [SmilingWolf](https://huggingface.co/SmilingWolf)：WD14 系列打标模型
- [llama.cpp](https://github.com/ggml-org/llama.cpp)：本地 LLM 推理引擎
- [ultralytics](https://github.com/ultralytics/ultralytics)：YOLO
- [Danbooru](https://danbooru.donmai.us/) 标签体系及 [danbooru-tags-data-zh](https://huggingface.co/datasets/ame-la/danbooru-tags-data-zh) 中文词典
- [FastAPI](https://fastapi.tiangolo.com/)、[Vue 3](https://vuejs.org/)

## 许可证

本项目采用 [GNU Affero General Public License v3.0](LICENSE)（AGPL-3.0）开源，版权所有 © 2026 WLDFC。

通俗地说：

- **可以免费用、随便改**。个人使用没有任何限制，也不用署名。
- **把 Taguya（或基于它修改的版本）再发给别人时**，必须同样以 AGPL-3.0 开源，并保留原作者署名。
- **把它打包进你自己的软件再发布**，整个软件都得跟着开源；想闭源商用，不能直接使用本项目的代码。

选用 AGPL-3.0 是因为 YOLO 功能依赖的 [ultralytics](https://github.com/ultralytics/ultralytics) 及其模型本身就是 AGPL-3.0，保持一致才不会冲突。

第三方组件和模型（WD14、llama.cpp、Vue、FastAPI、YOLO 权重等）遵循它们各自的许可证，不在本项目许可证的覆盖范围内。
