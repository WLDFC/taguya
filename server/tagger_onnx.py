"""WD14 系列 ONNX 打标引擎（onnxruntime，CUDA EP 优先、CPU 兜底）。

约定模型目录：models/<模型名>/model.onnx + selected_tags.csv
（由 scripts/download_model.py 下载 SmilingWolf 系列模型）
"""
import csv
import hashlib
import json
import os
import threading
from importlib import metadata
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .config import CACHE_DIR, MODELS_DIR

# selected_tags.csv 的 category 编码
CAT_GENERAL, CAT_ARTIST, CAT_COPYRIGHT, CAT_CHARACTER, CAT_META = 0, 1, 3, 4, 9
# 缓存仅保留 >0.05 的分数（阈值一般 >=0.3，足够还原结果，体积小一个数量级）
CACHE_SCORE_FLOOR = 0.05


def _score_cache_file(image_path: str, mtime: float, model_name: str) -> Path:
    key = hashlib.sha1(
        f"{image_path}|{mtime}|{model_name}".encode("utf-8", "surrogateescape")
    ).hexdigest()[:24]
    return CACHE_DIR / "tagcache" / f"{key}.json"


def load_score_cache(image_path: str, mtime: float, model_name: str):
    f = _score_cache_file(image_path, mtime, model_name)
    if not f.exists():
        return None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("mtime") == mtime and d.get("model") == model_name:
            return d["scores"]
    except Exception:
        pass
    return None


def save_score_cache(image_path: str, mtime: float, model_name: str, scores: dict):
    f = _score_cache_file(image_path, mtime, model_name)
    f.parent.mkdir(parents=True, exist_ok=True)
    sparse = {k: round(v, 4) for k, v in scores.items() if v > CACHE_SCORE_FLOOR}
    f.write_text(json.dumps({"mtime": mtime, "model": model_name, "scores": sparse},
                            ensure_ascii=False), encoding="utf-8")


class WD14Tagger:
    def __init__(self):
        self._lock = threading.RLock()
        self.session = None
        self.model_name = None
        self.size = 448
        self.layout = "NHWC"      # 输入布局：WD14 为 NHWC，cl_tagger 为 NCHW
        self.normalize = False    # 是否把 0-255 缩放到 0-1（NCHW 模型需要）
        self.tag_names = []
        self.tag_categories = []
        self.provider = "cpu"

    def loaded(self) -> bool:
        return self.session is not None

    def status(self) -> dict:
        return {
            "loaded": self.loaded(),
            "model": self.model_name,
            "provider": self.provider,
            "models": self.list_models(),
        }

    def list_models(self) -> list:
        if not MODELS_DIR.exists():
            return []
        return sorted(
            d.name for d in MODELS_DIR.iterdir()
            if d.is_dir() and (d / "model.onnx").exists() and (d / "selected_tags.csv").exists()
        )

    @staticmethod
    def _import_ort():
        # 不导入 torch；仅在已验证的 cu130 配对下复用其运行库（含 cuDNN）。
        # 旧 cu124 环境仍使用系统库，避免跨 CUDA 主版本预加载，见 ADR-013。
        import onnxruntime as ort
        if os.name == "nt" and ort.__version__ == "1.32.0":
            try:
                torch_dist = metadata.distribution("torch")
            except metadata.PackageNotFoundError:
                torch_dist = None
            if torch_dist is not None and torch_dist.version == "2.14.1+cu130":
                lib = Path(torch_dist.locate_file("torch/lib"))
                ort.preload_dlls(directory=str(lib))
        return ort

    def load(self, model_name: str) -> dict:
        with self._lock:
            if self.session is not None and self.model_name == model_name:
                return self.status()
            d = MODELS_DIR / model_name
            model_file = d / "model.onnx"
            if not model_file.exists():
                raise FileNotFoundError(
                    f"模型不存在：{model_file}（运行 scripts/download_model.py 下载）")
            ort = self._import_ort()
            opts = ort.SessionOptions()
            sess, last_err = None, None
            for providers in (["CUDAExecutionProvider", "CPUExecutionProvider"],
                              ["CPUExecutionProvider"]):
                try:
                    sess = ort.InferenceSession(str(model_file), opts, providers=providers)
                    self.provider = sess.get_providers()[0]
                    break
                except Exception as e:
                    last_err = e
            if sess is None:
                raise RuntimeError(f"onnxruntime 初始化失败：{last_err}")

            names, cats = [], []
            with open(d / "selected_tags.csv", encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    names.append(row["name"])
                    cats.append(int(row["category"]))

            # 自动识别输入布局：WD14 为 NHWC（[N,H,W,3]），cl_tagger 为 NCHW（[N,3,H,W]）；
            # 两者尺寸轴位置不同，cl_tagger 的 H/W 还是动态维度，只能回退到默认 448。
            shape = sess.get_inputs()[0].shape
            if len(shape) == 4 and isinstance(shape[1], int) and shape[1] == 3:
                self.layout = "NCHW"
                self.normalize = True   # 该类模型输入为 BGR 0-1
                hw = [d for d in shape[2:] if isinstance(d, int) and d > 0]
            elif len(shape) == 4 and isinstance(shape[3], int) and shape[3] == 3:
                self.layout = "NHWC"
                self.normalize = False  # WD14 输入为 BGR 0-255
                hw = [d for d in shape[1:3] if isinstance(d, int) and d > 0]
            else:
                raise RuntimeError(f"不支持的模型输入形状：{shape}")
            self.size = hw[0] if hw else 448
            self.tag_names, self.tag_categories = names, cats
            self.session, self.model_name = sess, model_name
            return self.status()

    def _preprocess(self, img: Image.Image) -> np.ndarray:
        img = ImageOps.exif_transpose(img).convert("RGB")
        size = self.size
        canvas = Image.new("RGB", (size, size), (255, 255, 255))  # 白底补边
        scale = min(size / img.width, size / img.height)
        nw, nh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas.paste(img, ((size - nw) // 2, (size - nh) // 2))
        arr = np.asarray(canvas, dtype=np.float32)
        arr = arr[:, :, ::-1]  # RGB -> BGR（WD14 训练输入为 BGR）
        if self.normalize:
            arr /= 255.0       # cl_tagger 等 NCHW 模型要求 0-1
        if self.layout == "NCHW":
            arr = np.transpose(arr, (2, 0, 1))
        return np.expand_dims(arr, 0)

    def infer(self, image_path: str) -> dict:
        """推理返回 {标签名: 分数} 原始分数（不含阈值筛选）。"""
        with self._lock:
            if self.session is None:
                raise RuntimeError("模型尚未加载")
            session, names = self.session, self.tag_names
        img = Image.open(image_path)
        x = self._preprocess(img)
        inp_name = session.get_inputs()[0].name
        out = session.run(None, {inp_name: x})[0][0]
        # WD14 的 ONNX 图内已含 sigmoid，直接输出概率；cl_tagger 输出原始 logits，
        # 需要按最小值/最大值判断并补一次 sigmoid（概率必然落在 0-1）。
        if out.size and (out.min() < 0.0 or out.max() > 1.0):
            out = 1.0 / (1.0 + np.exp(-out))
        return {names[i]: float(out[i]) for i in range(min(len(names), len(out)))}

    def pick_tags(self, scores: dict, gen_th=0.35, char_th=0.85,
                  exclude_rating=True, keep_underscores=True) -> list:
        """按阈值筛选标签，按置信度降序。返回 [{name, score}]。"""
        picked = []
        for name, cat in zip(self.tag_names, self.tag_categories):
            s = scores.get(name, 0.0)
            if (cat == CAT_GENERAL and s >= gen_th) \
                    or (cat == CAT_CHARACTER and s >= char_th) \
                    or (cat == CAT_META and not exclude_rating and s >= 0.35):
                picked.append((name, s))
        picked.sort(key=lambda x: -x[1])
        out = []
        for name, s in picked:
            label = name if keep_underscores else name.replace("_", " ")
            out.append({"name": label, "score": round(s, 3)})
        return out


TAGGER = WD14Tagger()
