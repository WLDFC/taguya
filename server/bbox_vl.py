"""GGUF 视觉语言模型语义粗定位：提示词构建、输出解析与 bbox 数据合并。

模型只负责「语义找框」（粗定位），输出 [{"label": "...", "box": [x1,y1,x2,y2]}]，
坐标 0-1000 相对整图；解析后转换为系统统一的归一化 cx,cy,w,h，并标记 source="vl"。
"""
import json
import re

MAX_BOXES = 10
ALLOWED_SOURCES = ("yolo", "vl", "manual")

_ZONE_H = ("左", "中", "右")
_ZONE_V = ("上", "中", "下")


def _zone_of(cx: float, cy: float) -> str:
    """按框中心把画面划成九宫格方位，返回类似「左中」「右下」的描述。"""
    h = _ZONE_H[0 if cx < 1 / 3 else (2 if cx > 2 / 3 else 1)]
    v = _ZONE_V[0 if cy < 1 / 3 else (2 if cy > 2 / 3 else 1)]
    if h == "中" and v == "中":
        return "画面中央"
    return f"{h}{v}"


def position_hint(found: list) -> str:
    """把定位结果转成辅助自然语言描述的文字提示（不输出成单独标签）。"""
    lines = []
    for b in found or []:
        cx, cy = float(b["x"]), float(b["y"])
        w, h = float(b["w"]), float(b["h"])
        area = w * h
        size = "较大主体" if area >= 0.25 else ("较小物体" if area <= 0.04 else "中等大小")
        lines.append(
            f"- {b.get('cls_name') or 'object'}：位于{_zone_of(cx, cy)}"
            f"（框中心 x={cx:.2f}, y={cy:.2f}，宽 {w * 100:.0f}%、高 {h * 100:.0f}%，{size}）")
    return "\n".join(lines)


def build_guided_prompt(prompt: str, found: list) -> str:
    """在原始描述提示词后附加定位参考，引导模型在自然语言中体现目标与大致方位。"""
    base = (prompt or "").strip()
    hint = position_hint(found)
    if not hint:
        return base
    return (
        base + "\n\n视觉定位参考（用于把握画面中的目标及其大致方位，"
        "请自然地融入描述，不要照抄列表、不要输出坐标或单独罗列方位标签）：\n"
        + hint
    )


def build_prompt(target: str = "") -> str:
    """构造细粒度定位提示词：target 为空时由模型自行拆分人物/服饰/物品/背景并分别给框。"""
    target = (target or "").strip()
    if target:
        task = (f"请在图片中找出「{target}」，为每个符合的目标分别给出紧贴目标的边界框"
                "（不要只用一个框概括整个画面）。")
    else:
        task = (
            f"请把图片拆成多个可定位的视觉元素，分别给出边界框（最多 {MAX_BOXES} 个）。\n"
            "需要分别框出：\n"
            "1) 人物/角色的头部、身体或主要部位（不要只用一个框包住整个人物）；\n"
            "2) 明显的服饰与配件：帽子、发饰、领口/领带/蝴蝶结、上衣、袖子/袖口、裙子/裙摆、手套、鞋袜等；\n"
            "3) 手持物或身边物品；\n"
            "4) 背景中可辨认的物体：天空、建筑、窗户、家具、树木等。\n"
            "每个目标单独一个紧贴目标的框，不要用整图大框代替细节。"
        )
    return (
        "你是图像细粒度定位助手。" + task + "\n"
        "只输出一个 JSON 数组，不要输出任何解释、前后缀或 Markdown 代码块。每个元素只包含两个字段：\n"
        '[{"label":"简短的类别名","box":[x1,y1,x2,y2]}]\n'
        "box 为左上角 (x1,y1) 到右下角 (x2,y2)，坐标为 0-1000 的整数（相对整张图片）；"
        "坐标按常见阅读方向理解。\n"
        "label 用简短类别名（如 head、dress、bow、hair_flower、book、window、sky）。\n"
        "不要输出 image_id、bbox_2d、description 等额外字段，不要重复同一元素。\n"
        "目标不存在就跳过；完全纯色、没有可辨认内容时才输出 []。"
    )


def resolve_prompt(custom: str = "", target: str = "") -> str:
    """定位提示词入口：自定义内容非空时优先使用，否则回退内置提示词。"""
    text = (custom or "").strip()
    return text if text else build_prompt(target)


def _strip_fences(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*", "", t, flags=re.I)
    t = re.sub(r"\s*```$", "", t)
    return t.strip()


def _repair_json(text: str):
    """从模型输出中按括号配对扫描并修复轻微格式错误（缺尾巴/多余闭括号）。"""
    t = _strip_fences(text)
    start = next((i for i, ch in enumerate(t) if ch in "[{"), None)
    if start is None:
        return None
    stack, out, in_str, esc = [], [], False, False
    pairs = {"]": "[", "}": "{"}
    closers = {"[": "]", "{": "}"}
    for ch in t[start:]:
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
        elif ch in "[{":
            stack.append(ch)
            out.append(ch)
        elif ch in "]}":
            # 多余的闭括号直接丢弃，不匹配时按其对应的开括号处理
            if stack and pairs[ch] == stack[-1]:
                stack.pop()
                out.append(ch)
        else:
            out.append(ch)
    if in_str:
        return None
    while stack:
        out.append(closers[stack.pop()])
    try:
        return json.loads("".join(out))
    except Exception:
        return None


def _salvage_items(text: str) -> list:
    """从被截断/残缺的 JSON 文本中抢救完整对象（例如模型输出被 max_tokens 截断）。"""
    t = _strip_fences(text)
    items = []
    for m in re.finditer(r"\{[^{}]*\}", t):
        chunk = m.group(0)
        obj = None
        try:
            obj = json.loads(chunk)
        except Exception:
            obj = _repair_json(chunk)
        if isinstance(obj, dict) and _coords_from_item(obj):
            items.append(obj)
    return items


def _extract_json(text: str):
    """尽量从模型自由输出中提取 JSON；提取失败返回 None。"""
    t = _strip_fences(text)
    try:
        return json.loads(t)
    except Exception:
        pass
    for op, cl in (("[", "]"), ("{", "}")):
        i, j = t.find(op), t.rfind(cl)
        if i != -1 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except Exception:
                continue
    return _repair_json(t)


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().rstrip("%")
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _clean_label(label, target: str) -> str:
    s = re.sub(r"\s+", " ", str(label or "")).strip()
    if not s:
        s = (target or "").strip() or "object"
    return s[:60]

def _coords_from_item(item):
    """从单个结果对象/数组里提取 4 个坐标数值，支持 box/bbox/x1y1x2y2/x,y,w,h。"""
    if isinstance(item, (list, tuple)):
        if len(item) >= 4:
            return [_num(v) for v in item[:4]], "xyxy"
        return None
    if not isinstance(item, dict):
        return None
    box = (item.get("box") or item.get("bbox") or item.get("box_2d") or item.get("bbox_2d")
           or item.get("coordinates") or item.get("location") or item.get("xyxy")
           or item.get("rect"))
    if isinstance(box, dict):
        x1 = _num(box.get("x1", box.get("left", box.get("xmin"))))
        y1 = _num(box.get("y1", box.get("top", box.get("ymin"))))
        x2 = _num(box.get("x2", box.get("right", box.get("xmax"))))
        y2 = _num(box.get("y2", box.get("bottom", box.get("ymax"))))
        vals = [x1, y1, x2, y2]
        return (vals, "xyxy") if all(v is not None for v in vals) else None
    if isinstance(box, (list, tuple)) and len(box) >= 4:
        return [_num(v) for v in box[:4]], "xyxy"
    if all(k in item for k in ("x1", "y1", "x2", "y2")):
        vals = [_num(item[k]) for k in ("x1", "y1", "x2", "y2")]
        return (vals, "xyxy") if all(v is not None for v in vals) else None
    if all(k in item for k in ("x", "y", "w", "h")):
        vals = [_num(item[k]) for k in ("x", "y", "w", "h")]
        return (vals, "xywh") if all(v is not None for v in vals) else None
    if isinstance(box, (list, tuple)) and len(box) == 2:
        # 可能是 {"box": [x, y], ...} 之类的残缺格式，忽略
        return None
    return None


def _normalize_box(vals, kind: str):
    """坐标换算成 0-1；兼容模型输出 0-1 或 0-1000 两种尺度。返回 (x1,y1,x2,y2) 或 None。"""
    if any(v is None for v in vals):
        return None
    if kind == "xywh":
        x, y, w, h = vals
        # 若像 0-1000 尺度则除以 1000；否则视为 0-1 归一化
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 <= w <= 1 and 0 <= h <= 1):
            x, y, w, h = x / 1000.0, y / 1000.0, w / 1000.0, h / 1000.0
        x1, y1, x2, y2 = x, y, x + w, y + h
    else:
        x1, y1, x2, y2 = vals
        if not (0 <= x1 <= 1 and 0 <= y1 <= 1 and 0 <= x2 <= 1 and 0 <= y2 <= 1):
            x1, y1, x2, y2 = x1 / 1000.0, y1 / 1000.0, x2 / 1000.0, y2 / 1000.0
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    x1, x2 = max(0.0, min(1.0, x1)), max(0.0, min(1.0, x2))
    y1, y2 = max(0.0, min(1.0, y1)), max(0.0, min(1.0, y2))
    if x2 - x1 < 0.005 or y2 - y1 < 0.005:
        return None
    return x1, y1, x2, y2


def _iou(a, b) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    return inter / (area_a + area_b - inter) if area_a + area_b - inter > 0 else 0.0


def parse_boxes(text: str, target: str = "", max_boxes: int = MAX_BOXES) -> list:
    """解析模型输出，返回 [{cls_name, x, y, w, h, conf: None, source: "vl"}]。

    空结果（[] / 找不到 / NONE）返回 []；输出完全无法解析时抛 ValueError。
    """
    raw = _extract_json(text)
    if raw is None:
        # 模型输出可能被 max_tokens 截断：抢救前面已闭合的完整框对象
        salvaged = _salvage_items(text)
        if salvaged:
            raw = salvaged
    if raw is None:
        plain = _strip_fences(text).lower().strip(" .。!！")
        if plain in ("", "none", "null", "[]", "无", "找不到", "没有找到"):
            if plain == "":
                raise ValueError("模型返回空内容")
            return []
        raise ValueError(f"模型输出无法解析为框 JSON：{_strip_fences(text)[:80]}")

    if isinstance(raw, dict):
        listed = None
        for k in ("boxes", "objects", "detections", "results", "items", "data"):
            if isinstance(raw.get(k), list):
                listed = raw[k]
                break
        if listed is not None:
            raw = listed
        elif _coords_from_item(raw):
            # 单个框对象
            raw = [raw]
        else:
            raise ValueError(f"模型输出不是框数组：{str(raw)[:80]}")

    if not isinstance(raw, list):
        raise ValueError(f"模型输出不是框数组：{str(raw)[:80]}")

    out, seen = [], []
    for item in raw:
        if len(out) >= max_boxes:
            break
        if isinstance(item, dict):
            label = (item.get("label") or item.get("name") or item.get("cls_name")
                     or item.get("class") or item.get("object"))
        else:
            label = None
        got = _coords_from_item(item)
        if not got:
            continue
        norm = _normalize_box(*got)
        if not norm:
            continue
        x1, y1, x2, y2 = norm
        name = _clean_label(label, target)
        # 同类且高度重叠视为重复框
        if any(name == sn and _iou(norm, sb) >= 0.9 for sn, sb in seen):
            continue
        seen.append((name, norm))
        out.append({
            "cls_name": name,
            "x": round((x1 + x2) / 2, 6),
            "y": round((y1 + y2) / 2, 6),
            "w": round(x2 - x1, 6),
            "h": round(y2 - y1, 6),
            "conf": None,
            "source": "vl",
        })
    return out


def _xyxy_of(b: dict):
    x, y, w, h = float(b["x"]), float(b["y"]), float(b["w"]), float(b["h"])
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def build_storage(found: list) -> dict:
    """把解析结果转成 bbox.json 存储结构（新文件/覆盖写入）。"""
    classes, boxes = [], []
    for b in found:
        name = _clean_label(b.get("cls_name"), "object")
        if name not in classes:
            classes.append(name)
        boxes.append({
            "cls": classes.index(name),
            "x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"],
            "conf": None, "source": "vl",
        })
    return {"classes": classes, "boxes": boxes}


def merge_storage(existing: dict, found: list) -> dict:
    """追加模式：保留现有框，把 VL 框追加进去（同类高度重叠自动去重）。"""
    if not existing:
        return build_storage(found)
    classes = [str(c) for c in existing.get("classes") or []]
    boxes = [dict(b) for b in existing.get("boxes") or []]
    for b in found:
        name = _clean_label(b.get("cls_name"), "object")
        if name not in classes:
            classes.append(name)
        cls_i = classes.index(name)
        cand = (b["x"], b["y"], b["w"], b["h"])
        dup = False
        for old in boxes:
            if old.get("cls") != cls_i:
                continue
            try:
                ob = (old["x"], old["y"], old["w"], old["h"])
            except Exception:
                continue
            if _iou(_xyxy_of({"x": cand[0], "y": cand[1], "w": cand[2], "h": cand[3]}),
                    _xyxy_of({"x": ob[0], "y": ob[1], "w": ob[2], "h": ob[3]})) >= 0.9:
                dup = True
                break
        if dup:
            continue
        boxes.append({"cls": cls_i, "x": cand[0], "y": cand[1], "w": cand[2],
                      "h": cand[3], "conf": None, "source": "vl"})
    return {"classes": classes, "boxes": boxes}
