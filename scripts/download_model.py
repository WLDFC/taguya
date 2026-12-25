"""下载 WD14 打标模型到 models/ 目录（支持断点续传，官方源失败自动切国内镜像）。

用法：
    venv\\Scripts\\python.exe scripts\\download_model.py                     # 默认下载 eva02-large-v3
    venv\\Scripts\\python.exe scripts\\download_model.py wd-v1-4-convnextv2-tagger-v2
"""
import os
import sys
from pathlib import Path

# 国内网络下 Xet 传输协议会挂起而非报错，禁用后走普通 HTTP（失败可触发镜像回退）
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MODELS = {
    "wd-eva02-large-tagger-v3": "SmilingWolf/wd-eva02-large-tagger-v3",
    "wd-vit-large-tagger-v3": "SmilingWolf/wd-vit-large-tagger-v3",
    "wd-swinv2-tagger-v3": "SmilingWolf/wd-swinv2-tagger-v3",
    "wd-v1-4-convnextv2-tagger-v2": "SmilingWolf/wd-v1-4-convnextv2-tagger-v2",
    "wd-v1-4-moat-tagger-v2": "SmilingWolf/wd-v1-4-moat-tagger-v2",
    "wd-v1-4-vit-tagger-v2": "SmilingWolf/wd-v1-4-vit-tagger-v2",
}
DEFAULT = "wd-eva02-large-tagger-v3"
MIRROR = "https://hf-mirror.com"


def _download(repo: str, dest: Path):
    from huggingface_hub import snapshot_download
    print(f"下载 {repo} -> {dest}")
    snapshot_download(repo_id=repo, local_dir=str(dest),
                      allow_patterns=["model.onnx", "selected_tags.csv"])
    print("下载完成")


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    repo = MODELS.get(name)
    if not repo:
        print(f"未知模型 {name}，可选：\n  " + "\n  ".join(MODELS))
        sys.exit(1)
    from server.config import MODELS_DIR
    dest = MODELS_DIR / name
    try:
        _download(repo, dest)
    except Exception as e:
        if os.environ.get("HF_ENDPOINT") != MIRROR:
            print(f"官方源失败（{e}），切换国内镜像 hf-mirror.com 重试...")
            os.environ["HF_ENDPOINT"] = MIRROR
            os.execv(sys.executable, [sys.executable, __file__, name])
        print(f"下载失败：{e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
