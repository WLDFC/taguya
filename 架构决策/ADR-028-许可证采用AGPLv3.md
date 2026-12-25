# ADR-028 许可证采用 AGPL-3.0

**状态**：已采纳　**日期**：2026-12-26

## 背景

开源必须附带许可证，否则他人在法律上无权使用、修改和再分发。选型受依赖关系制约：

- YOLO 功能依赖 `ultralytics`（`requirements.txt` 里是 `ultralytics>=8.3`，`server/detector_yolo.py` 运行时导入）。这个包和它的官方模型权重（如 `yolov8m.pt`）都是 **AGPL-3.0**。Ultralytics 的立场是：使用它的项目要么整体以 AGPL-3.0 开源，要么购买商业授权。
- 其余主要依赖是宽松许可证：llama.cpp（MIT）、Vue（MIT）、FastAPI（MIT）、PyTorch（BSD-3）、ONNX Runtime（MIT）、transformers（Apache-2.0）。

## 决策

- 项目整体采用 **GNU Affero General Public License v3.0（AGPL-3.0）**，与 ultralytics 保持一致。
- 仓库根目录放 `LICENSE`：gnu.org 的官方全文（661 行、34,523 字节），不做任何修改。
- README 末尾用通俗语言说明三条要点（个人随便用；再分发必须同样开源并署名；打包进自己的软件再发布则整个软件都要开源），并说明选 AGPL 的原因。
- 第三方组件和模型沿用各自的许可证，不在本项目许可证的覆盖范围内。
- `LICENSE` 列入发行包的根文件清单，更新包和完整包都随包附带（见 ADR-030）。

## 被否决的方案

- **MIT / Apache-2.0**：最宽松，但无权替 ultralytics 那部分授予宽松许可，存在冲突。除非把 YOLO 改成不默认安装的可选组件，否则不可行。
- **GPL-3.0**：可以和 AGPL-3.0 的依赖共存，但对这个本地工具来说，它和 AGPL 的实际差别只在「网络服务」条款，不如直接和依赖保持一致。

## 后果

- 任何人分发修改版，或把它并入自己的软件，都必须以 AGPL-3.0 开源；想闭源商用不能直接使用本项目的代码。
- AGPL 最严格的「网络服务」条款对本工具几乎不起作用——它只约束把软件做成在线服务提供给别人使用的情况。
- 将来如果想改用宽松许可证，需要先把 YOLO 功能拆成不随项目默认安装的可选组件，并另立 ADR。

## 验证

- 推送后 GitHub 自动把仓库识别为「GNU Affero General Public License v3.0」。
