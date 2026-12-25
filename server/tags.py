"""标签文件读写与备份。

存储格式按文件夹选择：
- txt（默认）：与图片同名 .txt，UTF-8 无 BOM
- caption：与图片同名 .caption，UTF-8 无 BOM（每张图一个文件）
- auto：文件夹已有 .caption 文件时用 caption，否则用 txt

分割方式同样按文件夹选择：comma（逗号分隔标签）| paragraph（整段自然语言）。
"""
import hashlib
import os
import tempfile
import threading
import time
from pathlib import Path

from .config import BACKUP_DIR, load as cfg_load


WRITE_LOCK = threading.RLock()

TXT_EXT = ".txt"
CAPTION_EXT = ".caption"
STORE_TXT = "txt"
STORE_CAPTION = "caption"
STORE_FORMATS = (STORE_TXT, STORE_CAPTION)
SPLIT_MODES = ("comma", "paragraph")
FORMAT_MODES = ("auto",) + STORE_FORMATS

# 文件夹 → 设置缓存：批量操作时避免每个文件都读一遍 config.json
_SETTING_CACHE = {}      # (name, 规范化文件夹) → (value, monotonic)
_CAPTION_DIR_CACHE = {}  # 规范化文件夹 → (目录 mtime_ns, 是否含 .caption, monotonic)
_CACHE_TTL = 1.0


def clear_split_cache():
    """配置里的分割方式或存储格式变更后调用，让下一次读文件立即生效。"""
    _SETTING_CACHE.clear()
    _CAPTION_DIR_CACHE.clear()


def _folder_key(folder) -> str:
    return os.path.normcase(str(folder)) if folder else ""


def _folder_setting(name: str, folder, default: str, valid: tuple,
                    cfg_key: str) -> str:
    key = _folder_key(folder)
    cache_key = (name, key)
    now = time.monotonic()
    hit = _SETTING_CACHE.get(cache_key)
    if hit and now - hit[1] < _CACHE_TTL:
        return hit[0]
    value = default
    try:
        modes = (cfg_load().get("tags") or {}).get(cfg_key) or {}
        for k, v in modes.items():
            if os.path.normcase(str(k)) == key:
                value = v
                break
    except Exception:
        pass
    if value not in valid:
        value = default
    _SETTING_CACHE[cache_key] = (value, now)
    return value


def split_mode(folder) -> str:
    """读取文件夹的标签分割方式：comma | paragraph，默认 comma。"""
    return _folder_setting("split", folder, "comma", SPLIT_MODES, "split_by_folder")


def format_mode(folder) -> str:
    """读取文件夹的标注存储格式：auto | txt | caption，默认 auto。"""
    return _folder_setting("format", folder, "auto", FORMAT_MODES, "format_by_folder")


def _folder_has_caption(folder) -> bool:
    """文件夹内是否存在任意 .caption 文件（按目录 mtime + TTL 缓存）。"""
    key = _folder_key(folder)
    try:
        mtime = os.stat(folder).st_mtime_ns
    except OSError:
        return False
    now = time.monotonic()
    hit = _CAPTION_DIR_CACHE.get(key)
    if hit and hit[0] == mtime and now - hit[2] < _CACHE_TTL:
        return hit[1]
    found = False
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_file() and entry.name.lower().endswith(CAPTION_EXT):
                    found = True
                    break
    except OSError:
        found = False
    _CAPTION_DIR_CACHE[key] = (mtime, found, now)
    return found


def store_kind(image_path) -> str:
    """当前图片应使用的存储：txt | caption。auto 时文件夹含 .caption 就用 caption。"""
    folder = Path(image_path).parent
    mode = format_mode(folder)
    if mode in STORE_FORMATS:
        return mode
    return STORE_CAPTION if _folder_has_caption(folder) else STORE_TXT


def _sidecar(image_path, kind: str = None) -> Path:
    """图片对应的标注文件路径（同名 .txt 或 .caption）。"""
    kind = kind if kind in STORE_FORMATS else store_kind(image_path)
    return Path(image_path).with_suffix(CAPTION_EXT if kind == STORE_CAPTION else TXT_EXT)


def tag_file(image_path) -> Path:
    """图片的标注文件路径（同名 .txt 或 .caption）。"""
    return _sidecar(image_path)


# ---------- 统一读写 ----------

def read_tag_bytes(image_path: str):
    """返回该图片标注内容的字节。"""
    try:
        return _sidecar(image_path).read_bytes()
    except FileNotFoundError:
        return None


def read_entry_text(image_path: str):
    """返回该图片标注的原始文本（不含分割解析）。"""
    try:
        return _sidecar(image_path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None


def parse_tags(raw: bytes, image_path: str = None) -> list:
    text = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    folder = Path(image_path).parent if image_path else None
    if split_mode(folder) == "paragraph":
        text = text.strip()
        return [text] if text else []
    return [t.strip() for t in text.split(",") if t.strip()]


def read_tags(image_path: str):
    raw = read_tag_bytes(image_path)
    return None if raw is None else parse_tags(raw, image_path)


def _write_text(image_path: str, text: str, before_replace=None):
    """写入同名标注文件（.txt / .caption）；传入 before_replace 时用临时文件原子替换。"""
    with WRITE_LOCK:
        f = _sidecar(image_path)
        if before_replace is None:
            f.write_text(text, encoding="utf-8")
            return
        target = f.resolve()
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
                temp = Path(out.name)
                out.write(text.encode("utf-8"))
            before_replace()
            temp.replace(target)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


def write_tags(image_path: str, tags: list, *, before_replace=None, layout: str = None):
    """写入整份标签。

    layout 为 None 时跟随文件夹的分割方式（编辑现有内容用）；
    打标结果传入 "comma"，不受编辑面板「整段不分割」影响。
    """
    mode = layout if layout in SPLIT_MODES else split_mode(Path(image_path).parent)
    if mode == "paragraph":
        # 整段模式：一个元素就是整段；多个元素用换行连接，避免再被逗号切开
        text = "\n".join(str(t).strip() for t in tags if str(t).strip())
    else:
        text = ", ".join(str(t) for t in tags)
    _write_text(image_path, text, before_replace)


def append_caption(image_path: str, caption: str, *, before_replace=None):
    """在标注末尾追加描述行，与原有内容之间空一行；文件不存在或为空时直接写入。"""
    raw = read_tag_bytes(image_path)
    old = raw.decode("utf-8-sig", errors="replace") if raw else ""
    text = f"{old.rstrip()}\n\n{caption}" if old.strip() else caption
    _write_text(image_path, text, before_replace)


def has_tag(image_path: str) -> bool:
    """该图片是否已有标注（同名 .txt 或 .caption 文件存在）。"""
    return _sidecar(image_path).is_file()


def restore_entry(image_path: str, existed: bool, content: str, store: str = None):
    """撤销批量操作：恢复单条标注（写/删同名 .txt 或 .caption）。

    store 传入操作发生时的存储类型；不传则按当前配置判定。
    """
    with WRITE_LOCK:
        kind = store if store in STORE_FORMATS else store_kind(image_path)
        f = _sidecar(image_path, kind)
        if existed:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(content or "", encoding="utf-8")
        else:
            f.unlink(missing_ok=True)


def backup_tags(image_path: str, stamp=None, *, snapshot=None):
    """备份现有标注（包括空文件）。"""
    with WRITE_LOCK:
        stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
        raw = read_tag_bytes(image_path) if snapshot is None else snapshot
        if raw is None:
            return None
        f = _sidecar(image_path)
        relative = Path(stamp)
        if snapshot is not None:
            key = os.fsencode(os.path.normcase(str(f.resolve())))
            relative /= hashlib.sha256(key).hexdigest()
        relative /= f.name
        dest = BACKUP_DIR / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        if snapshot is None:
            dest.write_bytes(raw)
        else:
            # 多个所选图片可能共用一个 txt，保留本次审阅的第一份备份。
            try:
                with dest.open("xb") as out:
                    out.write(raw)
            except FileExistsError:
                pass
        return f"backup/{relative.as_posix()}"
