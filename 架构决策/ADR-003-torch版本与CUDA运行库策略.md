# ADR-003 torch 版本与 CUDA 运行库策略

**状态**：已废弃（被 [ADR-013](ADR-013-统一CUDA13与空间优化.md) 取代；以下保留历史记录）　**日期**：2026-11-18
**修订**：2026-11-20 —— 本条所述"GPU 推理隐式依赖系统 CUDA 13（启动日志 cu12 DLL 警告可忽略）"的结论经事故复盘后升级为强制规范：**onnxruntime 推理路径内禁止 import torch**，详见 [ADR-010](ADR-010-WD14推理进程禁止导入torch.md)。

## 背景

用户系统装有 CUDA 13 工具包。安装时 PyTorch 官方源在国内速度极差（实测几十 KB/s 且中途断流），且 onnxruntime-gpu 的 CUDA 构建版本与 torch 自带运行库之间存在版本匹配问题。

## 决策与实测结论

1. **torch 选 cu124 而非 cu130**：wheel 自带完整 CUDA 运行库，系统装的 CUDA 13 工具包互不干扰（驱动向下兼容）。cu128/cu130 也可用，但 cu124 版本恰好能从用户 pip 缓存直接提取，**跳过 2.7GB 下载**（官方源当日实测不可用）。
2. **onnxruntime-gpu ≥1.32 是按 CUDA 13 构建的**：加载 torch 自带的 CUDA 12 DLL 会失败（控制台有警告），但在装有系统 CUDA 13 的机器上会自动从系统 PATH 找到 CUDA 13 运行库，GPU EP 正常工作。本机可用；若需分发到无 CUDA 13 的机器，补装 `nvidia-*-cu13` 系列 pip 包（约 1.5GB）即可自包含。
3. **install.bat 三级兜底**：本地 `wheels/` → `scripts/extract_torch_from_cache.py` 从 pip 缓存提取 → 官方源下载。
4. 用户已清理 C 盘 pip 缓存（3.3GB），第 2 级兜底随之失效，属用户知情选择。

## 后果

- 正面：零下载完成安装；系统 CUDA 不被污染
- 负面/代价：GPU 推理隐式依赖系统 CUDA 13 运行库（启动日志有 cu12 DLL 加载失败的警告，可忽略）；换机器部署需注意
