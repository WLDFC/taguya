# ADR-024 标注格式按文件夹可选：同名 TXT / captions.json

**状态**：已采纳　**日期**：2026-12-18

## 背景

原先标签与自然语言 caption 都写在 `图片名.txt` 里，仅通过文件夹级「分割方式（comma / paragraph）」区分解析方式（ADR-021）。用户希望兼容另一类标注工具的做法：整个文件夹用一份 `captions.json`（键为图片文件名，值为 caption 文本或标签列表），而不必为每张图生成同名 txt。两种存储需要能在同一个工具里按文件夹切换，且不能破坏旧 txt 文件夹。

## 决策

- 在 `config.json` 增加 `tags.format_by_folder`：文件夹绝对路径 → `auto` | `txt` | `captions_json`；`auto`（默认）时文件夹内存在 `captions.json` 就用它，否则使用同名 `图片名.txt`。
- `captions.json` 为 JSON 对象，键是图片文件名，值兼容三种写法：
  - 字符串：`"1girl, solo"` 或整段 caption；
  - 字符串数组：`["1girl", "solo"]`；
  - 对象：含 `caption` / `text` / `description` / `tags` 之一。
- 写入统一使用字符串形式，只改当前图片对应的键，保留同文件里其他图片条目；采用原子写入（临时文件 + 替换），遇到损坏的 JSON 拒绝覆盖并报错。
- 读取与编辑解析仍受 ADR-021 的分割方式控制：`comma` 按逗号拆标签，`paragraph` 整段作为一个 caption；打标/描述写入不因编辑面板的「整段不分割」改变标签拼接规则（ADR-021 补充）。
- 图片库扫描时 `has_tag` 同时识别同名 txt（非空）与 `captions.json` 条目；批量操作清单记录原存储类型，撤销与清理同时处理两种存储。
- 界面入口：标签编辑标题栏与 Tagger 打标面板各一个格式下拉（自动识别 / 同名 TXT / captions.json），选择按文件夹记忆。

## 限制

- 切换格式**不会迁移**已有标注：txt 不会自动搬进 `captions.json`，反之亦然。
- `captions.json` 是文件夹级单文件，写入需要整份读改写；多进程或外部编辑器同时修改时以冲突检查报错为准。
- 损坏 JSON 时读写均报错，不做自动重建，避免覆盖用户数据。
- 不提供 `.caption` 单文件扩展名格式（当时讨论过但未采用）。

## 验证

- 存储层 21 项实测通过：txt 默认、auto 识别、三种 JSON 值写法、整段模式、显式 captions_json、备份/撤销/清理、损坏 JSON 保护。
- API 联动测试：批量添加标签 → 撤销 → 清理，确认写回原存储类型。
- 审阅写入冲突检测通过：`captions.json` 条目自预览后被修改时提示「标签文件自预览后已变化」。
- `py_compile`、`app.js` 语法、HTML div 配对检查通过。
