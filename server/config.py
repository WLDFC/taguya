"""全局配置与目录管理：config.json 持久化，缓存/备份/模型目录约定。"""
import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
BACKUP_DIR = DATA_DIR / "backup"
MODELS_DIR = ROOT / "models"
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULTS = {
    "last_folder": None,
    "recent_folders": [],
    "tagger": {
        "model": "",
        "general_threshold": 0.35,
        "character_threshold": 0.85,
        "keep_underscores": False,
        "replace_underscores": True,
        "exclude_rating": True,
        "trigger_words": "",
        "trigger_pos": "front",
    },
    "detector": {
        "model": "",
        "conf": 0.25,
        "iou": 0.45,
        # AI 定位结果是否保存到 bbox.json（默认不保存，仅用于显示与引导描述）
        "vl_save_bbox": False,
        # 导出 YOLO 数据集时是否包含 VL 粗框（默认不包含，避免污染训练标注）
        "export_include_vl": False,
    },
    "translator": {
        "provider": "dict",
        "tr_mode": "append",
        "ms_key": "",
        "ms_region": "global",
    },
    "describe": {
        "engine": "gguf",
        "prompt": "Describe this image in one concise English sentence, covering subject, appearance, action, clothing and background.",
        "policy": "fill_empty",
        # 思考模式：先推理再给描述（更详细，速度较慢）；关闭则直接输出正文
        "thinking": True,
        # 单次回复生成上限（思考 + 正文共用），需明显大于实际描述长度
        "max_tokens": 2048,
        # 输出 bbox 的定位提示词自定义内容；空字符串表示使用内置默认提示词
        "vl_prompt": "",
        # 描述前是否先用提示词生成 bbox（关闭则直接描述，速度更快、不显示识别框）
        "vl_locate": True,
        # 批量描述是否边生成边写入（跳过预览；否则先预览、应用时会重新跑模型）
        "direct_write": True,
    },
    "gguf": {
        "ctx": 8192,
        # GPU 卸载层数（llama-server -ngl）：99 表示全部卸载到 GPU，0 表示纯 CPU
        "n_gpu_layers": 99,
        # CPU 线程数（llama-server -t）：0 表示由 llama.cpp 自动选择
        "threads": 0,
        # 额外模型路径：目录（子文件夹=模型 / 平铺 .gguf）或单个 .gguf 文件
        "extra_paths": [],
    },
    "tags": {
        # 文件夹路径 → 分割方式：comma（逗号分隔标签）| paragraph（整段自然语言）
        "split_by_folder": {},
        # 文件夹路径 → 标注存储格式：auto（有 .caption 就用）| txt | caption
        "format_by_folder": {},
    },
}

_lock = threading.Lock()


def ensure_dirs():
    for d in (DATA_DIR, CACHE_DIR / "thumbs", CACHE_DIR / "tagcache", BACKUP_DIR, MODELS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    ensure_dirs()
    cfg = {}
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    return _deep_merge(DEFAULTS, cfg)


def save(cfg: dict):
    with _lock:
        ensure_dirs()
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def update(patch: dict) -> dict:
    cfg = _deep_merge(load(), patch)
    save(cfg)
    return cfg
