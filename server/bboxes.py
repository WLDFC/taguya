"""识别框数据读写。工作格式：图片同名 .bbox.json（避免与标签 .txt / YOLO 标注 .txt 冲突）。

格式：
{
    "classes": ["person", "cat"],          # 该文件引用的类别名列表（类别索引按此文件内的顺序）
    "boxes": [
        {"cls": 0, "x": 0.5, "y": 0.5, "w": 0.3, "h": 0.4, "conf": 0.92, "source": "yolo"}
    ]
}
坐标均为 YOLO 约定的归一化 cx, cy, w, h（0-1，相对整图）。conf 为 null 表示无置信度。
source 标记框来源：yolo（YOLO 检测）| vl（GGUF 语义粗框）| manual（手动画框）；
旧文件没有 source 时按 conf 推断（有 conf=yolo，无 conf=manual）。
"""
import json
from pathlib import Path

ALLOWED_SOURCES = ("yolo", "vl", "manual")


def _norm_source(box: dict) -> str:
    s = str(box.get("source") or "").strip().lower()
    if s in ALLOWED_SOURCES:
        return s
    return "manual" if box.get("conf") is None else "yolo"


def bbox_file(image_path: str) -> Path:
    return Path(image_path).with_suffix(".bbox.json")


def read_bboxes(image_path: str):
    f = bbox_file(image_path)
    if not f.exists():
        return None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(d, dict) or "boxes" not in d:
            return None
        d.setdefault("classes", [])
        d.setdefault("boxes", [])
        for b in d["boxes"]:
            if isinstance(b, dict):
                b["source"] = _norm_source(b)
        return d
    except Exception:
        return None


def write_bboxes(image_path: str, data: dict):
    f = bbox_file(image_path)
    boxes = []
    for b in data.get("boxes", []):
        try:
            cls = int(b.get("cls", 0))
            x = min(1.0, max(0.0, float(b.get("x", 0.5))))
            y = min(1.0, max(0.0, float(b.get("y", 0.5))))
            w = min(1.0, max(0.0, float(b.get("w", 0.1))))
            h = min(1.0, max(0.0, float(b.get("h", 0.1))))
            conf = b.get("conf")
            conf = round(float(conf), 3) if conf is not None else None
            source = _norm_source({**b, "conf": conf})
        except (TypeError, ValueError):
            continue
        boxes.append({"cls": cls, "x": round(x, 6), "y": round(y, 6),
                      "w": round(w, 6), "h": round(h, 6), "conf": conf,
                      "source": source})
    classes = [str(c) for c in data.get("classes", [])]
    f.write_text(json.dumps({"classes": classes, "boxes": boxes},
                            ensure_ascii=False, indent=1), encoding="utf-8")


def delete_bboxes(image_path: str):
    f = bbox_file(image_path)
    if f.exists():
        f.unlink()
