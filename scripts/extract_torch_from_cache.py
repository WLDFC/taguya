"""从 pip 的 HTTP 缓存提取已校验的 cu130 wheel 到 wheels/cu130。"""

import hashlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WHEELS_DIR = ROOT / "wheels" / "cu130"
WHEEL_TAG = "cp311-cp311-win_amd64"


@dataclass(frozen=True)
class Wheel:
    name: str
    version: str
    sha256: str

    @property
    def filename(self):
        return f"{self.name}-{self.version}-{WHEEL_TAG}.whl"

    @property
    def wheel_metadata(self):
        return f"{self.name}-{self.version}.dist-info/WHEEL"


TARGETS = (
    Wheel("torch", "2.14.1+cu130",
          "e98711737150b5a6451cbbfdb425abd5d1bea77f4a1a5d29c48d5ec41cd54949"),
    Wheel("torchvision", "0.29.1+cu130",
          "08f02295d26ccb2054cafc8c21feacf9022384d5a0cd006fbbf1d59623af7522"),
)


def check_python():
    if (sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 11)
            or sys.platform != "win32" or sysconfig.get_platform() != "win-amd64"):
        raise RuntimeError("CUDA 13.0 安装需要 Python 3.11 win64（CPython x64）。")


def verified_wheel(path, wheel):
    try:
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() == wheel.sha256:
                return True
    except FileNotFoundError:
        return False
    except OSError as error:
        print(f"[跳过] 无法读取 {path}：{error}", file=sys.stderr)
        return False
    print(f"[跳过] SHA-256 不匹配：{path}", file=sys.stderr)
    return False


def pip_http_cache():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "pip", "cache", "dir"],
        capture_output=True, encoding="utf-8", check=False,
    )
    if result.returncode == 0 and result.stdout.strip():
        return Path(result.stdout.strip()) / "http-v2"
    return None


def extract_cached_wheels(cache, targets, destination):
    """只复制通过 SHA-256 校验的缓存文件，返回已提取的 wheel 路径。"""
    if cache is None or not cache.is_dir():
        return {}

    remaining = {wheel.wheel_metadata: wheel for wheel in targets}
    found = {}
    for body in cache.rglob("*.body"):
        try:
            with zipfile.ZipFile(body) as archive:
                match = next(iter(remaining.keys() & archive.namelist()), None)
                wheel = remaining.get(match)
        except (OSError, zipfile.BadZipFile, UnicodeError):
            continue
        if wheel is None:
            continue

        try:
            destination.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=destination) as temporary:
                candidate = Path(temporary) / wheel.filename
                shutil.copyfile(body, candidate)
                if not verified_wheel(candidate, wheel):
                    continue
                output = destination / wheel.filename
                candidate.replace(output)
        except OSError as error:
            print(f"[跳过] 无法提取 pip 缓存 {body}：{error}", file=sys.stderr)
            continue

        found[wheel.name] = output
        del remaining[wheel.wheel_metadata]
        print(f"[安装] 使用已校验的 pip 缓存：{output}", flush=True)
        if not remaining:
            break
    return found


def main():
    try:
        check_python()
    except RuntimeError as error:
        print(f"[错误] {error}", file=sys.stderr)
        return 1

    missing = [wheel for wheel in TARGETS if not verified_wheel(WHEELS_DIR / wheel.filename, wheel)]
    if missing:
        found = extract_cached_wheels(pip_http_cache(), missing, WHEELS_DIR)
        for wheel in missing:
            if wheel.name not in found:
                print(f"[缓存] 缺少通过校验的 {wheel.filename}", file=sys.stderr)
        if len(found) != len(missing):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
