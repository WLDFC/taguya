"""为 Windows CPython 3.11 安装已校验的 PyTorch cu130 及应用依赖。"""

import argparse
import os
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path

from extract_torch_from_cache import (
    ROOT,
    TARGETS,
    WHEELS_DIR,
    check_python,
    extract_cached_wheels,
    pip_http_cache,
    verified_wheel,
)

OFFICIAL_INDEX = "https://download.pytorch.org/whl/cu130"
DEPENDENCY_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
PIP = [sys.executable, "-I", "-m", "pip"]


def local_wheel(wheel):
    candidates = (
        WHEELS_DIR / wheel.filename,
        WHEELS_DIR / wheel.name / wheel.filename,
        ROOT / ".cuda13-verified-downloads" / wheel.name / wheel.filename,
    )
    for candidate in candidates:
        if verified_wheel(candidate, wheel):
            print(f"[安装] 使用已校验的本地 wheel：{candidate}", flush=True)
            return candidate
    return None


def download_official_wheel(wheel, destination):
    destination.mkdir(parents=True)
    # 清除自定义 pip 索引和镜像配置，官方兜底只查 cu130 索引。
    env = {key: value for key, value in os.environ.items() if not key.startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    print(f"[安装] 从官方 cu130 索引下载 {wheel.filename}", flush=True)
    subprocess.run(
        [*PIP, "download", "--no-deps", "--no-cache-dir", "--only-binary=:all:",
         "--index-url", OFFICIAL_INDEX, "--dest", str(destination),
         f"{wheel.name}=={wheel.version}"],
        env=env, check=True,
    )
    candidate = destination / wheel.filename
    if not verified_wheel(candidate, wheel):
        raise RuntimeError(f"官方索引下载未得到通过 SHA-256 校验的 {wheel.filename}。")
    return candidate


def install():
    paths = {}
    missing = []
    for wheel in TARGETS:
        path = local_wheel(wheel)
        if path is None:
            missing.append(wheel)
        else:
            paths[wheel.name] = path

    with tempfile.TemporaryDirectory(prefix="tagger-cu130-") as directory:
        staging = Path(directory)
        if missing:
            paths.update(extract_cached_wheels(pip_http_cache(), missing, staging / "cache"))
        for wheel in missing:
            if wheel.name not in paths:
                paths[wheel.name] = download_official_wheel(wheel, staging / "official" / wheel.name)

        # 直接把两个已校验的 wheel 交给同一次解析，requirements.txt 包含 cu130 约束。
        print("[安装] 正在安装已校验的 PyTorch cu130 和其余依赖...", flush=True)
        subprocess.run(
            [*PIP, "install", "--index-url", DEPENDENCY_INDEX,
             "-r", str(ROOT / "requirements.txt"),
             *(str(paths[wheel.name]) for wheel in TARGETS)],
            check=True,
        )


def verify_installation():
    for wheel in TARGETS:
        actual = metadata.version(wheel.name)
        if actual != wheel.version:
            raise RuntimeError(f"{wheel.name} 安装版本为 {actual}，预期 {wheel.version}。")

    subprocess.run(
        [sys.executable, "-I", "-B", "-c", "import torch\n"
         "cuda = torch.version.cuda\n"
         "if cuda != '13.0':\n"
         "    raise SystemExit(f'torch.version.cuda={cuda!r}, expected 13.0')\n"
         "print(f'[OK] torch.version.cuda={cuda}')"],
        check=True,
    )
    print("[安装] 已验证 torch 和 torchvision 的 cu130 版本。", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-python", action="store_true", help="仅检查 Python 是否受支持")
    args = parser.parse_args()
    try:
        check_python()
        if not args.check_python:
            install()
            verify_installation()
    except subprocess.CalledProcessError as error:
        print(f"[错误] 安装或验证子进程失败（退出码 {error.returncode}），请查看上方输出。",
              file=sys.stderr)
        return 1
    except (RuntimeError, OSError, metadata.PackageNotFoundError) as error:
        print(f"[错误] {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
