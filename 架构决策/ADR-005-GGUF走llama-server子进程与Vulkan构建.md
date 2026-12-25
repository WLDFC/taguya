# ADR-005 GGUF 推理：llama-server 子进程 + Vulkan 构建

**状态**：已采纳　**日期**：2026-11-19

## 背景

GGUF 的两条常规接入路线各有坑：
- `llama-cpp-python`：Windows 上 pip 经常触发本地编译失败，CUDA 版 wheel 依赖社区源，长期维护成本高
- llama.cpp 官方预编译版：稳定，但要选对构建（CUDA 版要求本机 CUDA 运行库版本匹配——本项目环境恰好有 cu12/cu13 混用问题）

## 决策

1. **用官方预编译 `llama-server.exe`（Vulkan 版，37MB）作为子进程**：Vulkan 只依赖显卡驱动，完全绕开 CUDA 版本匹配问题；4060 Ti 上推理性能足够（模型加载 12s，描述/翻译秒级响应）
2. Python 侧 `server/gguf.py` 管理子进程生命周期：按需启动（`-ngl 99` 全层进 GPU）、`/health` 轮询健康检查（最长 240s）、捕获日志尾部供界面显示、切换模型先 stop 再 start
3. 调用走 OpenAI 兼容接口 `/v1/chat/completions`（`http://127.0.0.1:8123`），图片经 PIL EXIF 矫正后缩到 1024 再 base64 内嵌
4. llama-server 使用 `--no-webui` 关闭其自带界面

## 后果

- 正面：零编译、零 CUDA 依赖；升级 llama.cpp 只需换 exe；进程崩溃不影响主服务，可重新启动
- 负面：Vulkan 相比 CUDA 原生推理略慢（可接受）；多占一个端口（8123）
- 注意：`bin/llama/` 是引擎不是模型——用户可自带任意 llama.cpp 支持的 GGUF（含 mmproj 视觉投影器）放入 `models/gguf/`
