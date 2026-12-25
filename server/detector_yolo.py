"""YOLO 检测引擎（ultralytics，.pt 模型，CUDA 优先）。

模型放置于 models/yolo/*.pt，可从
https://github.com/ultralytics/assets/releases 下载（yolov8m.pt 约 50MB）。
"""
import threading

import numpy as np
from PIL import Image, ImageOps

from .config import MODELS_DIR

YOLO_DIR = MODELS_DIR / "yolo"


class YOLODetector:
    def __init__(self):
        self._lock = threading.RLock()
        self.model = None
        self.model_name = None
        self.device = "cpu"
        self.names = {}

    def status(self) -> dict:
        return {
            "loaded": self.model is not None,
            "model": self.model_name,
            "device": self.device,
            "models": self.list_models(),
        }

    def list_models(self) -> list:
        if not YOLO_DIR.exists():
            return []
        return sorted(p.name for p in YOLO_DIR.glob("*.pt"))

    def load(self, model_name: str) -> dict:
        with self._lock:
            if self.model is not None and self.model_name == model_name:
                return self.status()
            path = YOLO_DIR / model_name
            if not path.exists():
                raise FileNotFoundError(
                    f"检测模型不存在：{path}（请将 .pt 放入 models/yolo/ 目录）")
            from ultralytics import YOLO
            try:
                import torch
                self.device = "cuda" if torch.cuda.is_available() else "cpu"
            except Exception:
                self.device = "cpu"
            model = YOLO(str(path))
            self.model, self.model_name = model, model_name
            self.names = model.names or {}
            return self.status()

    def detect(self, image_path: str, conf=0.25, iou=0.45) -> list:
        """返回归一化框列表 [{cls, cls_name, x, y, w, h, conf}]（YOLO cx,cy,w,h）。"""
        with self._lock:
            if self.model is None:
                raise RuntimeError("检测模型尚未加载")
            model = self.model
        # 用 PIL + EXIF 矫正后转 BGR 数组，保证与前端展示方向一致
        img = ImageOps.exif_transpose(Image.open(image_path).convert("RGB"))
        arr = np.asarray(img)[:, :, ::-1]  # RGB -> BGR
        h, w = arr.shape[:2]
        results = model.predict(source=arr, conf=conf, iou=iou,
                                device=self.device, verbose=False)
        out = []
        r = results[0]
        names = r.names or self.names
        for b in r.boxes:
            x1, y1, x2, y2 = [float(v) for v in b.xyxy[0]]
            cls_i = int(b.cls[0])
            out.append({
                "cls": cls_i,
                "cls_name": str(names.get(cls_i, cls_i)) if isinstance(names, dict) else str(cls_i),
                "x": round(((x1 + x2) / 2) / w, 6),
                "y": round(((y1 + y2) / 2) / h, 6),
                "w": round((x2 - x1) / w, 6),
                "h": round((y2 - y1) / h, 6),
                "conf": round(float(b.conf[0]), 3),
            })
        return out


DETECTOR = YOLODetector()
