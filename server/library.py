"""图片库：文件夹扫描、缩略图生成与磁盘缓存。"""
import hashlib
import io
import os
import threading
from pathlib import Path

from PIL import Image, ImageOps

from . import tags as tagsio
from .config import CACHE_DIR

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
_thumb_lock = threading.Lock()


def clean_path(path: str) -> str:
    """清理用户粘贴的路径：去引号、去首尾空白、规范化。"""
    return os.path.normpath(str(path).strip().strip('"').strip())


def scan_folder(folder: str) -> list:
    root = Path(folder)
    if not root.is_dir():
        raise ValueError(f"目录不存在：{folder}")
    items = []
    for entry in os.scandir(root):
        if entry.is_file() and Path(entry.name).suffix.lower() in IMAGE_EXTS:
            try:
                st = entry.stat()
            except OSError:
                continue
            p = Path(entry.path)
            items.append({
                "name": entry.name,
                "path": str(p),
                "size": st.st_size,
                "mtime": st.st_mtime,
                "has_tag": tagsio.has_tag(str(p)),
                "has_bbox": p.with_suffix(".bbox.json").exists(),
            })
    items.sort(key=lambda x: x["name"].lower())
    return items


def _cache_key(path: str, mtime: float, size: int) -> str:
    h = hashlib.sha1(f"{path}|{mtime}|{size}".encode("utf-8", "surrogateescape")).hexdigest()[:24]
    return h


def thumbnail(path: str, box: int = 320) -> bytes:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"图片不存在：{path}")
    st = p.stat()
    thumb_dir = CACHE_DIR / "thumbs"
    cache_file = thumb_dir / f"{_cache_key(str(p), st.st_mtime, st.st_size)}_{box}.jpg"
    if cache_file.exists():
        return cache_file.read_bytes()
    with _thumb_lock:
        if cache_file.exists():
            return cache_file.read_bytes()
        img = Image.open(p)
        img = ImageOps.exif_transpose(img)
        img.thumbnail((box, box), Image.Resampling.LANCZOS)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        data = buf.getvalue()
        cache_file.write_bytes(data)
        return data
