"""图片重复/相似检测与损坏检查（仅依赖 Pillow，不引入额外库）。

重复检测用 dHash：缩到 9×8 灰度图，比较每行相邻像素，得到 64 位哈希；
两张图哈希的汉明距离越小越相似。用分带索引（4×16 位）避免 O(N²) 全量比较。
"""
from pathlib import Path

from PIL import Image, ImageOps

from .library import IMAGE_EXTS

DEFAULT_THRESHOLD = 6  # 64 位 dHash 汉明距离阈值，越小越严格
MAX_THRESHOLD = 8
_BANDS = 4
_BAND_BITS = 16
_BAND_MASK = (1 << _BAND_BITS) - 1


def dhash(img: Image.Image) -> int:
    """计算 64 位差异哈希。"""
    g = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = g.tobytes()
    value = 0
    for row in range(8):
        base = row * 9
        for col in range(8):
            value = (value << 1) | (1 if px[base + col] > px[base + col + 1] else 0)
    return value


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def scan_image(path: Path) -> dict:
    """完整解码图片并返回尺寸/大小/哈希；解码失败会抛异常（视为损坏）。"""
    st = path.stat()
    with Image.open(path) as img:
        img.load()  # 截断或损坏的数据在这里暴露
        try:
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass
        width, height = img.size
        return {"width": width, "height": height, "size": st.st_size,
                "hash": dhash(img)}


def _band_variants(value: int, max_dist: int):
    """枚举 16 位分带在 max_dist 位翻转内的所有可能值（用于分带索引召回）。"""
    yield value
    if max_dist >= 1:
        for i in range(_BAND_BITS):
            yield value ^ (1 << i)
    if max_dist >= 2:
        for i in range(_BAND_BITS):
            for j in range(i + 1, _BAND_BITS):
                yield value ^ (1 << i) ^ (1 << j)


def group_similar(entries: list, threshold: int = DEFAULT_THRESHOLD) -> list:
    """把哈希相近的图片按连通分量分组，返回重复组列表。"""
    n = len(entries)
    if n < 2:
        return []
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # 鸽巢原理：4 个 16 位分带里，总距离 <= threshold 时至少有一个分带距离
    # <= threshold // 4，所以只查分带距离在 max_band_dist 内的候选即可。
    max_band_dist = min(2, threshold // _BANDS)
    index = {}  # (band_idx, band_value) -> [item_idx]
    for i, e in enumerate(entries):
        h = e["hash"]
        for b in range(_BANDS):
            val = (h >> (b * _BAND_BITS)) & _BAND_MASK
            for v in _band_variants(val, max_band_dist):
                for j in index.get((b, v), ()):
                    if find(i) != find(j) and hamming(h, entries[j]["hash"]) <= threshold:
                        union(i, j)
        for b in range(_BANDS):
            val = (h >> (b * _BAND_BITS)) & _BAND_MASK
            index.setdefault((b, val), []).append(i)

    clusters = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)
    groups = []
    for idxs in clusters.values():
        if len(idxs) < 2:
            continue
        items = [entries[i] for i in idxs]
        items.sort(key=lambda x: (-x["size"], x["path"]))  # 默认保留体积最大的一张
        base = items[0]["hash"]
        group_items = [{
            "path": it["path"], "name": it["name"],
            "width": it["width"], "height": it["height"],
            "size": it["size"], "dist": hamming(base, it["hash"]),
        } for it in items]
        groups.append({
            "items": group_items,
            "saved_bytes": sum(it["size"] for it in items[1:]),
        })
    groups.sort(key=lambda g: (-g["saved_bytes"], g["items"][0]["name"].lower()))
    return groups


def check_folder(job, folder: str, threshold: int = DEFAULT_THRESHOLD):
    """后台任务主体：逐张解码、计算哈希，输出重复组与损坏列表。"""
    root = Path(folder)
    try:
        files = sorted(p for p in root.iterdir()
                       if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
        entries, corrupted = [], []
        for p in files:
            if job.cancel:
                break
            try:
                entries.append({"path": str(p), "name": p.name, **scan_image(p)})
            except Exception as e:
                size = 0
                try:
                    size = p.stat().st_size
                except OSError:
                    pass
                corrupted.append({"path": str(p), "name": p.name,
                                  "error": str(e) or type(e).__name__, "size": size})
            job.done += 1
        groups = group_similar(entries, threshold) if not job.cancel else []
        job.finish({"groups": groups, "corrupted": corrupted,
                    "total": len(files), "threshold": threshold,
                    "total_saved_bytes": sum(g["saved_bytes"] for g in groups)},
                   "cancelled" if job.cancel else "done")
    except Exception as e:
        job.finish(None, "error", str(e))


def delete_images(paths: list):
    """删除图片及其同名 .txt / .caption / .bbox.json；返回成功与失败清单。"""
    deleted, failed = [], []
    for raw in paths:
        p = Path(raw)
        if not p.is_file():
            failed.append({"path": str(p), "error": "文件不存在"})
            continue
        if p.suffix.lower() not in IMAGE_EXTS:
            failed.append({"path": str(p), "error": "不是支持的图片格式"})
            continue
        try:
            p.unlink()
        except OSError as e:
            failed.append({"path": str(p), "error": str(e)})
            continue
        sidecars = 0
        for sidecar in (p.with_suffix(".txt"), p.with_suffix(".caption"),
                        p.with_suffix(".bbox.json")):
            try:
                if sidecar.is_file():
                    sidecar.unlink()
                    sidecars += 1
            except OSError:
                pass
        deleted.append({"path": str(p), "sidecars": sidecars})
    return deleted, failed
