"""HF Transformers caption 引擎（PT 格式）：BLIP / Florence-2 等。

模型目录 models/hf/<名称>/（含 config.json + 模型权重）。
"""
import threading

from PIL import Image, ImageOps

from .config import MODELS_DIR

HF_DIR = MODELS_DIR / "hf"


class Captioner:
    def __init__(self):
        self._lock = threading.RLock()
        self.model = None
        self.processor = None
        self.kind = "blip"
        self.model_name = None
        self.device = "cpu"
        self.loading = False
        self.error = ""

    def status(self) -> dict:
        return {
            "loaded": self.model is not None,
            "loading": self.loading,
            "model": self.model_name,
            "device": self.device,
            "error": self.error,
            "models": self.list_models(),
        }

    def list_models(self) -> list:
        if not HF_DIR.exists():
            return []
        return sorted(d.name for d in HF_DIR.iterdir()
                      if d.is_dir() and (d / "config.json").exists())

    def _load_sync(self, name: str):
        import torch
        from transformers import AutoProcessor, AutoModelForCausalLM, BlipForConditionalGeneration
        d = HF_DIR / name
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.float16 if self.device == "cuda" else torch.float32
        if "florence" in name.lower():
            processor = AutoProcessor.from_pretrained(str(d), trust_remote_code=True)
            model = AutoModelForCausalLM.from_pretrained(
                str(d), trust_remote_code=True, torch_dtype=dtype).to(self.device)
            kind = "florence"
        else:  # BLIP 及默认
            processor = AutoProcessor.from_pretrained(str(d))
            model = BlipForConditionalGeneration.from_pretrained(
                str(d), torch_dtype=dtype).to(self.device)
            kind = "blip"
        self.processor, self.model, self.kind = processor, model.eval(), kind
        self.model_name = name

    def load(self, name: str) -> dict:
        with self._lock:
            if self.model is not None and self.model_name == name:
                return self.status()
            if not (HF_DIR / name / "config.json").exists():
                raise FileNotFoundError(
                    f"caption 模型不存在：{HF_DIR / name}（需包含 config.json 和权重）")
            self.loading, self.error = True, ""
            try:
                self._load_sync(name)
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
                raise RuntimeError(f"caption 模型加载失败：{e}") from e
            finally:
                self.loading = False
            return self.status()

    def caption(self, image_path: str, prompt: str = "") -> str:
        import torch
        with self._lock:
            if self.model is None:
                raise RuntimeError("caption 模型未加载")
            model, processor, kind, device = (self.model, self.processor,
                                              self.kind, self.device)
        img = ImageOps.exif_transpose(Image.open(image_path).convert("RGB"))
        if kind == "florence":
            inputs = processor(text=prompt or "<MORE_DETAILED_CAPTION>",
                               images=img, return_tensors="pt").to(device, torch.float16)
            gen = model.generate(input_ids=inputs["input_ids"],
                                 pixel_values=inputs["pixel_values"],
                                 max_new_tokens=128, num_beams=3)
            return processor.batch_decode(gen, skip_special_tokens=True)[0].strip()
        # BLIP 条件生成
        inputs = processor(images=img, text=prompt or None, return_tensors="pt").to(device)
        if device == "cuda":
            inputs = {k: (v.half() if v.dtype.is_floating_point else v)
                      for k, v in inputs.items()}
        gen = model.generate(**inputs, max_new_tokens=60)
        return processor.batch_decode(gen, skip_special_tokens=True)[0].strip()


CAPTIONER = Captioner()
