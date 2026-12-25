# ADR-010 WD14 推理进程禁止导入 torch（DLL 死锁事故）

**状态**：已采纳（历史事故与禁直接导入 torch 的规则保留；cu130 库预载策略由 [ADR-013](ADR-013-统一CUDA13与空间优化.md) 更新）　**日期**：2026-11-20

## 背景（实际事故）

用户一键打标 15 张图，任务永久卡在 0/15，服务进程 CPU 占用归零（挂死而非计算）。排查发现：server 进程内，WD14 引擎的 `_import_ort()` 先 `import torch`（加载 torch 自带的 **CUDA 12** 系列 DLL 并注册其 lib 目录），随后按 **CUDA 13** 构建的 onnxruntime-gpu 1.32 在同一进程加载系统 CUDA 13 运行库——两套 CUDA 运行库共存于一个进程时，首次创建 ONNX session 触发加载器死锁。独立脚本（check_tagger.py）能跑通、服务进程必挂，差异即在进程内已加载的其他 DLL。

## 决策

- **onnxruntime 推理路径内严禁 import torch**。`tagger_onnx._import_ort()` 只做 `import onnxruntime`
- 历史 cu124 环境不注册 torch 的 CUDA 12 DLL 目录，也不默认预载其 DLL。迁移到已验证 cu130 配对后，可按 ADR-013 显式定位同版本库目录并预载，仍不导入 torch 模块。
- WD14 推理本身不需要 torch；YOLO 与 HF caption 会各自按需导入。它们运行在同一服务进程，不同请求或线程不构成进程隔离，必须验证两种初始化顺序。

## 后果

- 正面：死锁根除，服务内 GPU 推理正常（CUDAExecutionProvider 实测）；进程更轻
- 负面/注意：将来若出现"一个进程内同时要 ORT + torch CUDA"的需求（如直接用 transformers 跑 Florence-2 的同进程混用场景），必须先评估 DLL 兼容性；真冲突时出路是把其中一侧放进独立子进程（参照 ADR-005 llama-server 的做法）
- 教训：**同进程混用两套 CUDA 运行库是死锁高发区**，任何新增引擎接线前先检查 import 顺序
