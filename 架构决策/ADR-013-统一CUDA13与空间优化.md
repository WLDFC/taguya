# ADR-013 统一 CUDA 13 与虚拟环境空间优化

**状态**：已采纳　**日期**：2026-11-20

## 背景

系统已卸载 CUDA Toolkit 12，仅保留 Toolkit 13.0，但旧虚拟环境的 `torch 2.6.0+cu124` / `torchvision 0.21.0+cu124` 自带 CUDA 12.4 DLL。卸载 Toolkit 不会移除 Python 包的运行库。用户要求统一到 CUDA 13，并检查是否能复用系统安装以节省空间。

## 决策

- Windows x64 / Python 3.11 使用官方 `torch 2.14.1+cu130`、`torchvision 0.29.1+cu130`，ONNX Runtime GPU 固定为本机验证的 `1.32.0`。安装时限定版本，本地 wheel 核对官方 SHA-256，不再接受 cu124 缓存或 cu128 下载兜底。
- 官方 Windows PyTorch wheel 随带运行库；本机安装 Toolkit 13.0 不等于安装了该 wheel 所需的全部 CUDA / cuDNN 组件。保留完整的 `torch/lib`，不删 DLL、不用全局 PATH 或符号链接强行替换库文件。
- WD14 的 `_import_ort()` 不导入 PyTorch 模块。在 Windows 下，仅对 `torch 2.14.1+cu130` + `onnxruntime-gpu 1.32.0` 的已验证配对，通过安装元数据定位 `torch/lib`，再显式调用 `ort.preload_dlls(directory=...)` 共享 CUDA/cuDNN。新环境实测系统 Toolkit 缺少 cuDNN，单纯依赖系统路径会在卷积时报 `cudnn64_9.dll` 缺失；不能将 CUDA EP 创建成功当作实际 GPU 推理成功。
- 空间优化使用 Windows 文件透明压缩，针对 PyTorch 的大型库文件试测收益，并在压缩后复测 GPU 推理。迁移验收时保留旧环境供回滚；验收后已按用户要求清理旧环境、完整下载包及迁移临时文件。

## 验证入口

```bat
venv\Scripts\python.exe -m pip check
venv\Scripts\python.exe scripts\check_cuda.py --order wd-first
venv\Scripts\python.exe scripts\check_cuda.py --order torch-first
```

检查包括 PyTorch CUDA 矩阵计算、torchvision GPU NMS、YOLO 本地模型检测和 WD14 真实推理。HF 模型存在时运行实际描述；没有模型时仅检查相关类可以导入并明确报告跳过。两种顺序均在同一 Python 进程完成，并输出实际 CUDA DLL 路径。

## 实测记录

Windows `GetFileInformationByHandleEx(FileStandardInfo)` 实测（文件大小与磁盘分配量分别统计）：

| 环境 | 文件内容字节 | 磁盘分配字节 |
|---|---:|---:|
| 旧 cu124 环境 | 5,712,502,247 | 5,780,764,992（约 5.38 GiB） |
| 新 cu130 环境，压缩前 | 4,104,292,947（约 3.82 GiB） | 未单独统计 |
| 新 cu130 环境，库压缩后 | 4,104,292,947 | 3,511,542,520（约 3.27 GiB） |

新旧当前环境磁盘分配差约 2.11 GiB。39 个 DLL 使用 `compact /C /EXE:XPRESS4K`，压缩报告节省 665,959,512 字节（约 635 MiB）。少量脚本重建和运行缓存会带来 KB 级变化。

两种初始化顺序均通过 CUDA 矩阵运算、GPU NMS、YOLO `cuda:0` 实际检测、WD14 CUDA EP 真实卷积推理；压缩和切换后复测通过。WD14 输出 10,861 个分数，最高分约 0.99782。服务 TestClient 首页、单图打标、单图检测及三图批量预览均通过。HF 模型目录为空，仅完成相关类导入，未验证实际描述生成。

迁移阶段曾保留旧环境 `venv-cu124-backup/`（约 5.38 GiB）、官方完整 wheel `.cuda13-verified-downloads/`（约 1.86 GiB），以及早期未完成下载 `.cuda13-download-20261120/`（约 14 MiB）。2026-11-20 验收后，已按用户要求删除以上目录及迁移基线、下载脚本和测量脚本。清理前后 H 盘可用空间分别为 94,688,378,880 和 102,486,036,480 字节，增加 7,797,657,600 字节（约 7.26 GiB）。当前仅保留正式 cu130 环境；相较迁移前环境净少占约 2.11 GiB。清理后 CUDA GPU 运算与 `pip check` 再次通过。

CUDA 13 的部分组件仍使用自己的 ABI 名称，如 `cufft64_12.dll`、`curand64_10.dll`、`cudnn64_9.dll`；名称数字不是 Toolkit 版本。实测核心运行库为 `cudart64_13.dll`、`cublas64_13.dll`，来自当前 `venv/Lib/site-packages/torch/lib/`。
