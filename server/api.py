"""REST API 路由。所有接口本地访问，图片路径由前端显式给出（本地工具，不做沙箱）。"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, StrictStr

from . import bboxes as bboxio
from . import config, image_check, jobs, library, tag_review
from . import tags as tagsio
from . import translate
from .detector_yolo import DETECTOR
from .gguf import LLAMA, MIN_CTX, MAX_CTX
from .tagger_onnx import TAGGER

UNDO_MANIFEST = config.DATA_DIR / "last_batch_op.json"

router = APIRouter(prefix="/api")


class EmptyBody(BaseModel):
    pass


def _check_path(path: str) -> Path:
    p = Path(path)
    if not p.exists():
        raise HTTPException(404, f"路径不存在：{path}")
    return p


def _resolve_tagger_args(cfg: dict, model=None, gen_th=None, char_th=None,
                         exclude_rating=None, keep_underscores=None) -> dict:
    t = cfg.get("tagger", {})
    models = TAGGER.list_models()
    model = model or t.get("model") or (models[0] if models else None)
    if not model:
        raise HTTPException(400, "没有可用打标模型，请先运行 scripts/download_model.py")
    return {
        "model": model,
        "gen_th": gen_th if gen_th is not None else t.get("general_threshold", 0.35),
        "char_th": char_th if char_th is not None else t.get("character_threshold", 0.85),
        "exclude_rating": exclude_rating if exclude_rating is not None else t.get("exclude_rating", True),
        "keep_underscores": keep_underscores if keep_underscores is not None else t.get("keep_underscores", True),
    }


# ---------- 配置 ----------

@router.get("/config")
def get_config():
    return config.load()


class ConfigPatch(BaseModel):
    patch: dict


@router.post("/config")
def set_config(p: ConfigPatch):
    cfg = config.update(p.patch)
    tagsio.clear_split_cache()
    return cfg


# ---------- 图片库 ----------

@router.get("/scan")
def scan(path: str, filter: str = "all"):
    folder = library.clean_path(path)
    try:
        items = library.scan_folder(folder)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if filter == "untagged":
        items = [i for i in items if not i["has_tag"]]
    elif filter == "tagged":
        items = [i for i in items if i["has_tag"]]
    # 记录最近文件夹
    cfg = config.load()
    rec = list(cfg.get("recent_folders", []))
    if folder in rec:
        rec.remove(folder)
    rec.insert(0, folder)
    config.update({"recent_folders": rec[:8], "last_folder": folder})
    return {"folder": folder, "total": len(items), "items": items}


@router.get("/thumb")
def thumb(path: str, size: int = 320):
    p = Path(library.clean_path(path))
    if not p.is_file():
        raise HTTPException(404, f"图片不存在：{path}")
    try:
        data = library.thumbnail(str(p), max(64, min(1024, size)))
    except Exception as e:
        raise HTTPException(500, f"缩略图失败：{e}")
    return Response(content=data, media_type="image/jpeg")


@router.get("/image")
def image(path: str):
    p = _check_path(library.clean_path(path))
    return FileResponse(p)


class OpenFolder(BaseModel):
    path: str


@router.post("/open_folder")
def open_folder(b: OpenFolder):
    """在资源管理器中打开文件夹。只接受目录：os.startfile 对文件会按默认关联程序直接运行。"""
    p = Path(library.clean_path(b.path))
    if not p.exists():
        raise HTTPException(404, f"路径不存在：{b.path}")
    if not p.is_dir():
        raise HTTPException(400, f"不是文件夹：{b.path}")
    target = str(p.absolute())
    try:
        os.startfile(target)
    except OSError as e:
        raise HTTPException(500, f"打开文件夹失败：{e}")
    return {"ok": True, "path": target}


# ---------- 标签 ----------

@router.get("/tags")
def get_tags(path: str):
    p = _check_path(library.clean_path(path))
    return {"path": str(p), "tags": tagsio.read_tags(str(p))}


class SaveTags(BaseModel):
    path: str
    tags: list
    # None=跟随文件夹分割方式（编辑保存）；comma=强制逗号（打标结果）
    layout: str = None


@router.post("/tags")
def save_tags(b: SaveTags):
    p = _check_path(library.clean_path(b.path))
    if b.layout not in (None, "comma", "paragraph"):
        raise HTTPException(400, f"未知 layout：{b.layout}")
    tagsio.write_tags(str(p), [str(t) for t in b.tags if str(t).strip()],
                      layout=b.layout)
    return {"ok": True, "file": str(tagsio.tag_file(str(p)))}


# ---------- 批量标签编辑（M3） ----------

@router.get("/all_tags")
def all_tags(path: str):
    """读取整个文件夹所有图片的标签，供前端筛选/统计。"""
    folder = Path(library.clean_path(path))
    if not folder.is_dir():
        raise HTTPException(400, f"目录不存在：{folder}")
    out = {}
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix.lower() in library.IMAGE_EXTS:
            t = tagsio.read_tags(str(p))
            if t:
                out[str(p)] = t
    return {"tags": out}


@router.get("/tag_summary")
def tag_summary(path: str, top: int = 500):
    """标签使用频次统计（降序）。"""
    folder = Path(library.clean_path(path))
    if not folder.is_dir():
        raise HTTPException(400, f"目录不存在：{folder}")
    counter = {}
    n_images = 0
    for p in folder.iterdir():
        if not (p.is_file() and p.suffix.lower() in library.IMAGE_EXTS):
            continue
        t = tagsio.read_tags(str(p))
        n_images += 1
        for tag in set(t or []):
            counter[tag] = counter.get(tag, 0) + 1
    summary = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[: max(1, min(5000, top))]
    return {"total_images": n_images, "summary": [[k, v] for k, v in summary]}


class BatchOp(BaseModel):
    paths: list
    op: str                      # add | remove | replace
    tags: list = []              # add/remove 用
    pattern: str = ""            # replace 用（正则）
    replacement: str = ""
    dry_run: bool = True


def _apply_batch_op(paths, op, tags, pattern, replacement, dry_run):
    if op not in ("add", "remove", "replace"):
        raise HTTPException(400, f"未知操作：{op}")
    tags = [str(t).strip() for t in tags if str(t).strip()]
    if op in ("add", "remove") and not tags:
        raise HTTPException(400, "标签列表为空")
    flags = 0
    if op == "replace":
        if not pattern:
            raise HTTPException(400, "正则表达式为空")
        try:
            rx = re.compile(pattern)
        except re.error as e:
            raise HTTPException(400, f"正则无效：{e}")

    stamp = time.strftime("%Y%m%d_%H%M%S")
    affected, examples, entries = 0, [], []
    for raw in paths:
        p = library.clean_path(raw)
        pp = Path(p)
        if not pp.is_file():
            continue
        with tagsio.WRITE_LOCK:
            old = tagsio.read_tags(p) or []
            if op == "add":
                new = list(old) + [t for t in tags if t not in old]
            elif op == "remove":
                new = [t for t in old if t not in tags]
            else:  # replace：逐个标签做正则替换，去掉替换后为空的标签，保序去重
                seen, new = set(), []
                for t in old:
                    nt = rx.sub(replacement, t).strip()
                    if not nt or nt in seen:
                        continue
                    seen.add(nt)
                    new.append(nt)
            if new == old:
                continue
            entries.append({"path": p, "existed": tagsio.has_tag(p),
                            "content": tagsio.read_entry_text(p) or "",
                            "store": tagsio.store_kind(p)})
            if not dry_run:
                tagsio.backup_tags(p, stamp)
                tagsio.write_tags(p, new)
        affected += 1
        if len(examples) < 20:
            examples.append({"path": p, "name": pp.name,
                             "before": old[:40], "after": new[:40]})

    if not dry_run and entries:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        UNDO_MANIFEST.write_text(json.dumps(
            {"stamp": stamp, "op": op, "entries": entries},
            ensure_ascii=False), encoding="utf-8")
    return {"affected": affected, "examples": examples, "stamp": stamp,
            "dry_run": dry_run}


@router.post("/tags/batch_op")
def tags_batch_op(b: BatchOp):
    return _apply_batch_op(b.paths, b.op, b.tags, b.pattern, b.replacement, b.dry_run)


@router.post("/tags/undo")
def tags_undo():
    """撤销最近一次批量标签操作（按操作前快照恢复）。"""
    if not UNDO_MANIFEST.exists():
        raise HTTPException(404, "没有可撤销的批量操作")
    try:
        manifest = json.loads(UNDO_MANIFEST.read_text(encoding="utf-8"))
    except Exception as e:
        raise HTTPException(500, f"撤销清单损坏：{e}")
    restored = 0
    with tagsio.WRITE_LOCK:
        for e in manifest.get("entries", []):
            tagsio.restore_entry(e["path"], bool(e.get("existed")),
                                 e.get("content", ""), e.get("store"))
            restored += 1
    UNDO_MANIFEST.unlink(missing_ok=True)
    return {"restored": restored, "op": manifest.get("op")}


class BatchEdit(BaseModel):
    """批量标签编辑（dataset-tag-editor 风格，确认后直接写入，不备份、不可撤销）。"""
    op: str                       # common | replace | remove
    paths: list
    # common：移除 common 集合，插入 edited
    common: list = []
    edited: list = []
    put_first: bool = False
    # replace
    search: str = ""
    replace: str = ""
    use_regex: bool = False
    where: str = "each"           # selected | each | whole
    selected_tags: list = []
    # remove
    remove_mode: str = "exact"    # exact | contains | regex
    value: str = ""


def _clean_tags(seq) -> list:
    seen, out = set(), []
    for t in seq:
        t = str(t).strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _apply_batch_edit(b: BatchEdit):
    if b.op not in ("common", "replace", "remove"):
        raise HTTPException(400, f"未知操作：{b.op}")
    common_set = set(_clean_tags(b.common))
    edited = _clean_tags(b.edited)
    selected = {str(t).strip() for t in b.selected_tags if str(t).strip()}

    rx = None
    if b.op == "replace":
        if not b.search:
            raise HTTPException(400, "搜索文本为空")
        if b.use_regex:
            try:
                rx = re.compile(b.search)
            except re.error as e:
                raise HTTPException(400, f"正则无效：{e}")
        if b.where not in ("selected", "each", "whole"):
            raise HTTPException(400, f"未知替换范围：{b.where}")
        if b.where == "selected" and not selected:
            raise HTTPException(400, "范围为「仅选中标签」但未提供选中标签")
    elif b.op == "remove":
        if b.remove_mode == "exact":
            targets = {t for t in (s.strip() for s in re.split(r"[,，]", b.value)) if t}
            if not targets:
                raise HTTPException(400, "移除内容为空")
        elif b.remove_mode == "contains":
            if not b.value.strip():
                raise HTTPException(400, "移除内容为空")
        elif b.remove_mode == "regex":
            if not b.value.strip():
                raise HTTPException(400, "移除内容为空")
            try:
                rx = re.compile(b.value)
            except re.error as e:
                raise HTTPException(400, f"正则无效：{e}")
        else:
            raise HTTPException(400, f"未知移除方式：{b.remove_mode}")

    def _sub(text: str) -> str:
        return rx.sub(b.replace, text) if rx is not None else text.replace(b.search, b.replace)

    needle = b.value.strip().lower()
    affected = changed = 0
    examples = []
    for raw in b.paths:
        p = library.clean_path(raw)
        pp = Path(p)
        if not pp.is_file():
            continue
        affected += 1
        with tagsio.WRITE_LOCK:
            old = tagsio.read_tags(p) or []
            if b.op == "common":
                rest = [t for t in old if t not in common_set]
                new = _clean_tags(edited + rest if b.put_first else rest + edited)
            elif b.op == "replace":
                if b.where == "whole":
                    new = _clean_tags(_sub(", ".join(old)).split(","))
                elif b.where == "selected":
                    new = _clean_tags(_sub(t) if t in selected else t for t in old)
                else:
                    new = _clean_tags(_sub(t) for t in old)
            else:  # remove
                if b.remove_mode == "exact":
                    new = [t for t in old if t not in targets]
                elif b.remove_mode == "contains":
                    new = [t for t in old if needle not in t.lower()]
                else:
                    new = [t for t in old if not rx.search(t)]
            if new == old:
                continue
            tagsio.write_tags(p, new)
        changed += 1
        if len(examples) < 20:
            examples.append({"path": p, "name": pp.name,
                             "before": old[:40], "after": new[:40]})
    return {"affected": affected, "changed": changed, "examples": examples, "op": b.op}


@router.post("/tags/batch_edit")
def tags_batch_edit(b: BatchEdit):
    return _apply_batch_edit(b)


class LibraryCheck(BaseModel):
    folder: str
    threshold: int = image_check.DEFAULT_THRESHOLD


@router.post("/library/check")
def library_check(b: LibraryCheck):
    """后台检查文件夹内重复/相似图片与损坏图片。"""
    folder = Path(library.clean_path(b.folder))
    if not folder.is_dir():
        raise HTTPException(400, f"目录不存在：{folder}")
    files = [p for p in folder.iterdir()
             if p.is_file() and p.suffix.lower() in library.IMAGE_EXTS]
    if not files:
        raise HTTPException(400, "当前文件夹没有图片")
    threshold = max(0, min(image_check.MAX_THRESHOLD, int(b.threshold)))
    job = jobs.JM.create("image_check", len(files))
    threading.Thread(target=image_check.check_folder,
                     args=(job, str(folder), threshold), daemon=True).start()
    return {"job_id": job.id, "total": len(files)}


class LibraryDelete(BaseModel):
    paths: list


@router.post("/library/delete")
def library_delete(b: LibraryDelete):
    """删除图片及其同名 .txt / .caption / .bbox.json。"""
    if not b.paths:
        raise HTTPException(400, "paths 为空")
    paths = [library.clean_path(p) for p in b.paths]
    deleted, failed = image_check.delete_images(paths)
    return {"deleted": deleted, "failed": failed,
            "deleted_count": len(deleted), "failed_count": len(failed)}


class CleanupTxt(BaseModel):
    folder: str
    dry_run: bool = False


@router.post("/tags/cleanup_txt")
def cleanup_txt(b: CleanupTxt):
    """删除文件夹内所有图片的同名标注：.txt 与 .caption（含空文件）；
    dry_run 只返回数量供前端确认。"""
    folder = Path(library.clean_path(b.folder))
    if not folder.is_dir():
        raise HTTPException(400, f"目录不存在：{folder}")
    images = [p for p in folder.iterdir()
              if p.is_file() and p.suffix.lower() in library.IMAGE_EXTS]
    txt_targets = [p.with_suffix(".txt") for p in images if p.with_suffix(".txt").is_file()]
    caption_targets = [p.with_suffix(".caption") for p in images
                       if p.with_suffix(".caption").is_file()]
    if b.dry_run:
        return {"count": len(txt_targets) + len(caption_targets),
                "txt_count": len(txt_targets), "caption_count": len(caption_targets)}
    deleted = {"txt": 0, "caption": 0}
    errors = []
    with tagsio.WRITE_LOCK:
        for ext, targets in (("txt", txt_targets), ("caption", caption_targets)):
            for t in targets:
                try:
                    t.unlink()
                    deleted[ext] += 1
                except OSError as e:
                    errors.append(f"{t.name}: {e}")
    return {"deleted": deleted["txt"] + deleted["caption"],
            "txt_deleted": deleted["txt"],
            "caption_deleted": deleted["caption"], "errors": errors}


# ---------- 翻译（M4） ----------

@router.get("/translate/status")
def translate_status():
    translate.ensure_dict()
    return {"dict": translate.dict_status(),
            "providers": ["dict", "dict_ms", "dict_google", "ms", "google"]}


@router.post("/translate/reload_dict")
def translate_reload_dict():
    return {"entries": translate.reload_dict()}


class TranslateOne(BaseModel):
    path: str
    provider: str = "dict"


@router.post("/translate/one")
def translate_one(b: TranslateOne):
    p = _check_path(library.clean_path(b.path))
    tags = tagsio.read_tags(str(p)) or []
    try:
        zh = translate.translate_texts(tags, b.provider) if tags else []
    except Exception as e:
        raise HTTPException(502, str(e))
    return {"path": str(p), "tags": tags, "zh": zh}


class TranslateTexts(BaseModel):
    texts: list
    provider: str = "llm"


@router.post("/translate/texts")
def translate_texts_api(b: TranslateTexts):
    """批量翻译任意文本（标签统计面板用）；provider=llm 走已加载的 GGUF 模型。"""
    texts = [str(t).strip() for t in b.texts if str(t).strip()]
    if not texts:
        return {"zh": []}
    if len(texts) > 200:
        raise HTTPException(400, "单次最多翻译 200 条，请分批提交")
    try:
        return {"zh": translate.translate_texts(texts, b.provider)}
    except Exception as e:
        raise HTTPException(502, str(e))


class TranslateBatch(BaseModel):
    paths: list
    provider: str = "dict"
    mode: str = "preview"      # preview | apply
    tr_mode: str = "append"    # append | replace
    max_preview: int = 50


@router.post("/translate/batch")
def translate_batch(b: TranslateBatch):
    if not b.paths:
        raise HTTPException(400, "paths 为空")
    if b.mode not in ("preview", "apply"):
        raise HTTPException(400, f"未知 mode：{b.mode}")
    if b.tr_mode not in ("append", "replace"):
        raise HTTPException(400, f"未知 tr_mode：{b.tr_mode}")
    job = jobs.JM.create("translate_batch", len(b.paths))
    threading.Thread(
        target=jobs.run_translate_job,
        args=(job, [library.clean_path(p) for p in b.paths], b.provider,
              b.mode, b.tr_mode, max(1, min(200, b.max_preview))),
        daemon=True,
    ).start()
    return {"job_id": job.id, "total": len(b.paths)}


# ---------- GGUF（llama-server）与视觉描述（M5） ----------

@router.get("/gguf/status")
def gguf_status():
    return LLAMA.status()


class GGUFStart(BaseModel):
    name: str = None
    ctx: int = None
    n_gpu_layers: int = None
    threads: int = None


@router.post("/gguf/start")
def gguf_start(b: GGUFStart = None):
    from .config import load as cfg_load
    name = (b and b.name) or None
    gguf_patch = {}
    if b and b.ctx is not None:
        if not (MIN_CTX <= b.ctx <= MAX_CTX):
            raise HTTPException(400, f"上下文长度需在 {MIN_CTX}-{MAX_CTX} tokens 之间")
        gguf_patch["ctx"] = b.ctx
    if b and b.n_gpu_layers is not None:
        if not (0 <= b.n_gpu_layers <= 999):
            raise HTTPException(400, "GPU 卸载层数需在 0-999 之间（99 表示全部卸载）")
        gguf_patch["n_gpu_layers"] = b.n_gpu_layers
    if b and b.threads is not None:
        if not (0 <= b.threads <= 64):
            raise HTTPException(400, "CPU 线程数需在 0-64 之间（0 表示自动）")
        gguf_patch["threads"] = b.threads
    if gguf_patch:
        config.update({"gguf": gguf_patch})
    if not name:
        models = LLAMA.list_models()
        name = models[0]["name"] if models else None
    if not name:
        raise HTTPException(400, "未指定 GGUF 模型，且未找到可用的 GGUF 模型")
    LLAMA.mark_loading(name)
    def _run():
        try:
            LLAMA.start(name)
        except Exception as e:
            LLAMA.log(f"启动失败：{e}")
    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True, "starting": name}


@router.post("/gguf/stop")
def gguf_stop(b: EmptyBody = None):
    LLAMA.stop()
    return {"ok": True}


class GgufPath(BaseModel):
    path: str


def _gguf_extra_paths():
    return list((config.load().get("gguf") or {}).get("extra_paths") or [])


@router.post("/gguf/paths")
def gguf_add_path(b: GgufPath):
    """添加额外的 GGUF 模型路径：包含 .gguf 的目录（子文件夹或平铺），或单个 .gguf 文件。"""
    raw = library.clean_path(b.path)
    p = Path(raw)
    if not p.exists():
        raise HTTPException(400, f"路径不存在：{raw}")
    if p.is_file():
        if p.suffix.lower() != ".gguf":
            raise HTTPException(400, "文件路径必须是 .gguf 模型文件")
        target = str(p.resolve())
    elif p.is_dir():
        has_gguf = any(p.glob("*.gguf")) or any(
            d.is_dir() and any(d.glob("*.gguf")) for d in p.iterdir())
        if not has_gguf:
            raise HTTPException(400, "该文件夹下没有找到 .gguf 模型（支持子文件夹布局或平铺）")
        target = str(p.resolve())
    else:
        raise HTTPException(400, "请选择包含 .gguf 模型的文件夹，或一个 .gguf 文件")
    dirs = _gguf_extra_paths()
    key = os.path.normcase(target)
    if not any(os.path.normcase(str(d)) == key for d in dirs):
        dirs.append(target)
        config.update({"gguf": {"extra_paths": dirs}})
    return {"ok": True, "extra_paths": dirs, "models": LLAMA.list_models()}


@router.post("/gguf/paths/remove")
def gguf_remove_path(b: GgufPath):
    key = os.path.normcase(str(b.path))
    dirs = [d for d in _gguf_extra_paths() if os.path.normcase(str(d)) != key]
    config.update({"gguf": {"extra_paths": dirs}})
    return {"ok": True, "extra_paths": dirs, "models": LLAMA.list_models()}


def _pick_folder_dialog(title: str) -> str:
    """用 PowerShell + WinForms 弹出系统文件夹选择框（本机 Windows），阻塞到用户选择或取消。

    结果写到临时文件再读回：PowerShell 5 重定向 stdout 的编码跟随系统代码页，
    中文路径经 stdout 传递容易乱码。
    """
    with tempfile.NamedTemporaryFile(delete=False, suffix=".txt") as f:
        out_file = Path(f.name)
    safe_title = title.replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$o = New-Object System.Windows.Forms.Form;"
        "$o.TopMost = $true; $o.ShowInTaskbar = $false;"
        "$o.WindowState = [System.Windows.Forms.FormWindowState]::Minimized;"
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
        f"$d.Description = '{safe_title}';"
        "$d.ShowNewFolderButton = $false;"
        "if ($d.ShowDialog($o) -eq [System.Windows.Forms.DialogResult]::OK) {"
        " [System.IO.File]::WriteAllText($env:GGUF_PICK_OUT, $d.SelectedPath,"
        " [System.Text.Encoding]::UTF8)"
        "}"
    )
    env = {**os.environ, "GGUF_PICK_OUT": str(out_file)}
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", script],
            env=env, timeout=600, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if not out_file.exists():
            return ""
        return out_file.read_text(encoding="utf-8").lstrip("\ufeff").strip()
    finally:
        out_file.unlink(missing_ok=True)


@router.post("/gguf/paths/pick")
def gguf_pick_path():
    """打开系统文件夹选择框，返回选中的文件夹路径；用户取消返回空字符串。"""
    try:
        path = _pick_folder_dialog("选择包含 GGUF 模型的文件夹")
    except Exception as e:
        raise HTTPException(500, f"打开文件夹选择框失败：{e}")
    return {"path": path}


def _describe_generation(cfg: dict, think=None):
    """解析描述生成的思考模式与 max_tokens；给图片和提示词留出上下文余量。"""
    if think is None:
        think = bool(cfg.get("thinking", True))
    try:
        max_tokens = int(cfg.get("max_tokens") or 2048)
    except (TypeError, ValueError):
        max_tokens = 2048
    try:
        ctx = LLAMA.ctx_size()
    except Exception:
        ctx = 8192
    max_tokens = max(256, min(max_tokens, max(256, ctx - 1024), 8192))
    return bool(think), max_tokens


class DescribeOne(BaseModel):
    path: str
    engine: str = "gguf"
    prompt: str = None
    think: bool = None


@router.post("/describe/one")
def describe_one(b: DescribeOne):
    p = _check_path(library.clean_path(b.path))
    cfg = config.load().get("describe", {})
    prompt = b.prompt if b.prompt is not None else cfg.get("prompt", "")
    engine = b.engine or cfg.get("engine", "gguf")
    if engine == "gguf" and not LLAMA.is_ready():
        raise HTTPException(400, LLAMA.not_ready_message())
    if engine == "gguf" and LLAMA.vision_error():
        raise HTTPException(400, LLAMA.vision_error())
    if engine == "gguf":
        think, max_tokens = _describe_generation(cfg, b.think)
        caption = LLAMA.chat(prompt, image_path=str(p), max_tokens=max_tokens,
                             enable_thinking=think)
    else:
        try:
            from .caption_hf import CAPTIONER
            # BLIP 用无条件生成；Florence-2 使用自身任务 token，不透传通用提示词
            caption = CAPTIONER.caption(str(p))
        except Exception as e:
            raise HTTPException(502, f"caption 引擎失败：{e}")
    caption = (caption or "").strip()
    if not caption:
        raise HTTPException(502, "模型返回空描述（可能思考内容占满了 max_tokens，请重试）")
    return {"path": str(p), "engine": engine, "caption": caption}


class DescribeBatch(BaseModel):
    paths: list
    engine: str = "gguf"
    prompt: str = None
    mode: str = "preview"      # preview | apply
    policy: str = "fill_empty"  # fill_empty | overwrite
    max_preview: int = 50
    think: bool = None


@router.post("/describe/batch")
def describe_batch(b: DescribeBatch):
    if not b.paths:
        raise HTTPException(400, "paths 为空")
    if b.mode not in ("preview", "apply"):
        raise HTTPException(400, f"未知 mode：{b.mode}")
    cfg = config.load().get("describe", {})
    prompt = b.prompt if b.prompt is not None else cfg.get("prompt", "")
    engine = b.engine or cfg.get("engine", "gguf")
    if engine == "gguf" and not LLAMA.is_ready():
        raise HTTPException(400, LLAMA.not_ready_message())
    if engine == "gguf" and LLAMA.vision_error():
        raise HTTPException(400, LLAMA.vision_error())
    if engine == "hf":
        from .caption_hf import CAPTIONER
        if CAPTIONER.model is None:
            raise HTTPException(400, "HF caption 模型未加载")
    think, max_tokens = _describe_generation(cfg, b.think)
    job = jobs.JM.create("describe_batch", len(b.paths))
    threading.Thread(
        target=jobs.run_describe_job,
        args=(job, [library.clean_path(p) for p in b.paths], engine, prompt,
              b.mode, b.policy, max(1, min(200, b.max_preview)),
              max_tokens, think),
        daemon=True,
    ).start()
    return {"job_id": job.id, "total": len(b.paths)}


# ---------- 定位引导视觉描述（GGUF 粗框 → 自然语言打标） ----------

class DescribeLocalizedOne(BaseModel):
    path: str
    engine: str = "gguf"
    prompt: str = None
    think: bool = None
    save_bbox: bool = False
    vl_prompt: str = None


@router.get("/describe/vl-prompt/default")
def describe_vl_prompt_default():
    """输出 bbox 的内置定位提示词（用于前端编辑弹窗的还原默认）。"""
    from . import bbox_vl
    return {"prompt": bbox_vl.build_prompt("")}


@router.post("/describe/localized")
def describe_localized_one(b: DescribeLocalizedOne):
    p = _check_path(library.clean_path(b.path))
    cfg = config.load()
    ds = cfg.get("describe", {})
    engine = b.engine or ds.get("engine", "gguf")
    if engine != "gguf":
        raise HTTPException(400, "定位引导描述仅支持 GGUF 视觉模型")
    if not LLAMA.is_ready():
        raise HTTPException(400, LLAMA.not_ready_message())
    if LLAMA.vision_error():
        raise HTTPException(400, LLAMA.vision_error())
    prompt = b.prompt if b.prompt is not None else ds.get("prompt", "")
    vl_prompt = b.vl_prompt if b.vl_prompt is not None else ds.get("vl_prompt", "")
    think, desc_tokens = _describe_generation(ds, b.think)
    _, vl_tokens = _vl_generation(cfg, think)
    from . import bbox_vl
    try:
        loc_text = LLAMA.chat(bbox_vl.resolve_prompt(vl_prompt), image_path=str(p),
                              max_tokens=vl_tokens, temperature=0.1,
                              enable_thinking=think)
        boxes = bbox_vl.parse_boxes(loc_text, "")
        guided = bbox_vl.build_guided_prompt(prompt, boxes)
        caption = (LLAMA.chat(guided, image_path=str(p), max_tokens=desc_tokens,
                              temperature=0.7, enable_thinking=think) or "").strip()
    except Exception as e:
        raise HTTPException(502, f"AI 定位并描述失败：{e}")
    if not caption:
        raise HTTPException(502, "模型返回空描述（可能思考内容占满了 max_tokens，请重试）")
    saved = False
    if b.save_bbox and boxes:
        existing = bboxio.read_bboxes(str(p))
        bboxio.write_bboxes(str(p), bbox_vl.merge_storage(existing, boxes))
        saved = True
    return {"path": str(p), "engine": engine, "caption": caption,
            "boxes": boxes, "saved_bbox": saved}


class DescribeLocalizedBatch(BaseModel):
    paths: list
    engine: str = "gguf"
    prompt: str = None
    mode: str = "preview"
    policy: str = "fill_empty"
    max_preview: int = 50
    think: bool = None
    save_bbox: bool = False
    vl_prompt: str = None


@router.post("/describe/localized/batch")
def describe_localized_batch(b: DescribeLocalizedBatch):
    if not b.paths:
        raise HTTPException(400, "paths 为空")
    if b.mode not in ("preview", "apply"):
        raise HTTPException(400, f"未知 mode：{b.mode}")
    if b.policy not in ("fill_empty", "append", "overwrite"):
        raise HTTPException(400, f"未知 policy：{b.policy}")
    cfg = config.load()
    ds = cfg.get("describe", {})
    engine = b.engine or ds.get("engine", "gguf")
    if engine != "gguf":
        raise HTTPException(400, "定位引导描述仅支持 GGUF 视觉模型")
    if not LLAMA.is_ready():
        raise HTTPException(400, LLAMA.not_ready_message())
    if LLAMA.vision_error():
        raise HTTPException(400, LLAMA.vision_error())
    prompt = b.prompt if b.prompt is not None else ds.get("prompt", "")
    vl_prompt = b.vl_prompt if b.vl_prompt is not None else ds.get("vl_prompt", "")
    think, desc_tokens = _describe_generation(ds, b.think)
    _, vl_tokens = _vl_generation(cfg, think)
    job = jobs.JM.create("describe_localized_batch", len(b.paths))
    threading.Thread(
        target=jobs.run_localized_describe_job,
        args=(job, [library.clean_path(p) for p in b.paths], prompt, b.mode,
              b.policy, max(1, min(200, b.max_preview)), vl_tokens, desc_tokens,
              think, b.save_bbox, vl_prompt),
        daemon=True,
    ).start()
    return {"job_id": job.id, "total": len(b.paths)}


# ---------- HF caption 引擎 ----------

@router.get("/captioner/status")
def captioner_status():
    from .caption_hf import CAPTIONER
    return CAPTIONER.status()


class CaptionerLoad(BaseModel):
    name: str = None


@router.post("/captioner/load")
def captioner_load(b: CaptionerLoad = None):
    from .caption_hf import CAPTIONER
    name = (b and b.name) or None
    if not name:
        models = CAPTIONER.list_models()
        name = models[0] if models else None
    if not name:
        raise HTTPException(400, "没有可用 caption 模型（models/hf/<名称>/）")
    def _run():
        try:
            CAPTIONER.load(name)
        except Exception as e:
            CAPTIONER.error = str(e)
    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True, "loading": name}


# ---------- 打标 ----------

@router.get("/tagger/status")
def tagger_status():
    return TAGGER.status()


class TaggerLoad(BaseModel):
    model: str


@router.post("/tagger/load")
def tagger_load(b: TaggerLoad):
    try:
        return TAGGER.load(b.model)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"模型加载失败：{e}")


class TaggerOne(BaseModel):
    path: str
    model: str = None
    general_threshold: float = None
    character_threshold: float = None
    exclude_rating: bool = None
    keep_underscores: bool = None
    trigger_words: list = None
    trigger_pos: str = "front"


@router.post("/tagger/one")
def tagger_one(b: TaggerOne):
    if b.trigger_pos not in ("front", "back"):
        raise HTTPException(400, f"未知触发词位置：{b.trigger_pos}")
    p = str(_check_path(library.clean_path(b.path)).absolute())
    cfg = config.load()
    a = _resolve_tagger_args(cfg, b.model, b.general_threshold, b.character_threshold,
                             b.exclude_rating, b.keep_underscores)
    stat = Path(p).stat()
    picked = jobs.pick_wd14(p, a["model"], (a["gen_th"], a["char_th"],
                                          a["exclude_rating"], a["keep_underscores"]), stat)
    if b.trigger_words:
        picked = jobs.inject_trigger_words(picked, b.trigger_words, b.trigger_pos)
    return {"path": p, "model": a["model"], "provider": TAGGER.provider,
            "tags": picked, "existing": tagsio.read_tags(p) or []}


class TaggerBatch(BaseModel):
    paths: list
    model: str = None
    general_threshold: float = None
    character_threshold: float = None
    exclude_rating: bool = None
    keep_underscores: bool = None
    mode: str = "preview"        # preview | apply
    policy: str = "fill_empty"   # fill_empty | overwrite | append
    max_preview: int = 50
    trigger_words: list = None
    trigger_pos: str = "front"


@router.post("/tagger/batch")
def tagger_batch(b: TaggerBatch):
    if not b.paths:
        raise HTTPException(400, "paths 为空")
    cfg = config.load()
    a = _resolve_tagger_args(cfg, b.model, b.general_threshold, b.character_threshold,
                             b.exclude_rating, b.keep_underscores)
    if b.mode not in ("preview", "apply"):
        raise HTTPException(400, f"未知 mode：{b.mode}")
    if b.policy not in ("fill_empty", "overwrite", "append"):
        raise HTTPException(400, f"未知 policy：{b.policy}")
    if b.trigger_pos not in ("front", "back"):
        raise HTTPException(400, f"未知触发词位置：{b.trigger_pos}")
    paths = [library.clean_path(p) for p in b.paths]
    if b.mode == "preview":
        paths = [str(Path(p).absolute()) for p in paths]
    job = jobs.JM.create("tagger_batch", len(paths))
    threading.Thread(
        target=jobs.run_tag_job,
        args=(job, paths, a["model"], a["gen_th"], a["char_th"],
              a["exclude_rating"], a["keep_underscores"], b.mode,
              b.policy, max(1, min(50, b.max_preview)),
              b.trigger_words or [], b.trigger_pos),
        daemon=True,
    ).start()
    return {"job_id": job.id, "total": job.total}


class ReviewItem(BaseModel):
    row_id: StrictStr
    removed_tags: list[StrictStr]


class ApplyReview(BaseModel):
    job_id: StrictStr
    items: list[ReviewItem]


def _job_review(jid: str):
    job = jobs.JM.get(jid)
    if job is None:
        raise HTTPException(404, "预览任务不存在或已失效")
    try:
        return job.review_snapshot()
    except tag_review.ReviewStateError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/tagger/apply_review")
def tagger_apply_review(b: ApplyReview):
    review = _job_review(b.job_id)
    try:
        selected = review.reserve([(item.row_id, item.removed_tags) for item in b.items])
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except tag_review.ReviewStateError as e:
        raise HTTPException(409, str(e)) from e
    job = jobs.JM.create("tagger_review_apply", len(selected))
    try:
        threading.Thread(target=tag_review.run_apply, args=(job, b.job_id, review, selected),
                         daemon=True).start()
    except RuntimeError as e:
        review.release(selected)
        job.finish(None, "error", str(e))
        raise HTTPException(503, "无法启动审阅写入任务") from e
    return {"job_id": job.id, "total": job.total}


# ---------- 识别框 ----------

@router.get("/bbox")
def get_bbox(path: str):
    p = _check_path(library.clean_path(path))
    return {"path": str(p), "data": bboxio.read_bboxes(str(p))}


class SaveBbox(BaseModel):
    path: str
    data: dict


@router.post("/bbox")
def save_bbox(b: SaveBbox):
    p = _check_path(library.clean_path(b.path))
    bboxio.write_bboxes(str(p), b.data or {})
    return {"ok": True, "file": str(bboxio.bbox_file(str(p)))}


# ---------- YOLO 检测 ----------

@router.get("/detector/status")
def detector_status():
    return DETECTOR.status()


class DetectorLoad(BaseModel):
    model: str


@router.post("/detector/load")
def detector_load(b: DetectorLoad):
    try:
        return DETECTOR.load(b.model)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"检测模型加载失败：{e}")


class DetectorOne(BaseModel):
    path: str
    model: str = None
    conf: float = None
    iou: float = None


@router.post("/detector/one")
def detector_one(b: DetectorOne):
    _check_path(library.clean_path(b.path))
    cfg = config.load()
    d = cfg.get("detector", {})
    models = DETECTOR.list_models()
    model = b.model or d.get("model") or (models[0] if models else None)
    if not model:
        raise HTTPException(400, "没有可用检测模型，请将 .pt 放入 models/yolo/")
    DETECTOR.load(model)
    conf = b.conf if b.conf is not None else d.get("conf", 0.25)
    iou = b.iou if b.iou is not None else d.get("iou", 0.45)
    boxes = DETECTOR.detect(library.clean_path(b.path), conf, iou)
    classes = [str(v) for v in DETECTOR.names.values()] if isinstance(DETECTOR.names, dict) else []
    return {"path": b.path, "model": model, "device": DETECTOR.device,
            "boxes": boxes, "model_classes": classes}


class DetectorBatch(BaseModel):
    paths: list
    model: str = None
    conf: float = None
    iou: float = None
    mode: str = "preview"        # preview | apply
    policy: str = "fill_empty"   # fill_empty | overwrite
    max_preview: int = 50


@router.post("/detector/batch")
def detector_batch(b: DetectorBatch):
    if not b.paths:
        raise HTTPException(400, "paths 为空")
    cfg = config.load()
    d = cfg.get("detector", {})
    models = DETECTOR.list_models()
    model = b.model or d.get("model") or (models[0] if models else None)
    if not model:
        raise HTTPException(400, "没有可用检测模型，请将 .pt 放入 models/yolo/")
    if b.mode not in ("preview", "apply"):
        raise HTTPException(400, f"未知 mode：{b.mode}")
    job = jobs.JM.create("detector_batch", len(b.paths))
    threading.Thread(
        target=jobs.run_detect_job,
        args=(job, [library.clean_path(p) for p in b.paths], model,
              b.conf if b.conf is not None else d.get("conf", 0.25),
              b.iou if b.iou is not None else d.get("iou", 0.45),
              b.mode, b.policy, max(1, min(200, b.max_preview))),
        daemon=True,
    ).start()
    return {"job_id": job.id, "total": len(b.paths)}


# ---------- AI 语义定位（GGUF 视觉模型粗框） ----------

def _vl_generation(cfg: dict, think=None):
    """解析语义定位的回复预算：细粒度多框输出较长，思考模式需要更多 token。"""
    if think is None:
        think = False
    # 定位输出是框 JSON：被截断时 parse_boxes 会从已闭合对象抢救；
    # 限制预算可避免模型话多时单张图生成几十秒（非思考 768 约够 10~15 个框，思考给 2048）
    max_tokens = 2048 if think else 768
    try:
        ctx = LLAMA.ctx_size()
    except Exception:
        ctx = 8192
    max_tokens = max(128, min(max_tokens, max(128, ctx - 1024), 4096))
    return bool(think), max_tokens


def _vl_target(cfg: dict, target=None) -> str:
    """可选限定目标；为空时由 LLM 自行判断并识别图中主要目标。"""
    return (target or "").strip()


class BboxVlOne(BaseModel):
    path: str
    target: str = None
    think: bool = None


@router.post("/bbox/vl")
def bbox_vl_one(b: BboxVlOne):
    p = _check_path(library.clean_path(b.path))
    cfg = config.load()
    target = _vl_target(cfg, b.target)
    if not LLAMA.is_ready():
        raise HTTPException(400, LLAMA.not_ready_message())
    think, max_tokens = _vl_generation(cfg, b.think)
    from . import bbox_vl
    try:
        text = LLAMA.chat(bbox_vl.build_prompt(target), image_path=str(p),
                          max_tokens=max_tokens, temperature=0.1,
                          enable_thinking=think)
        boxes = bbox_vl.parse_boxes(text, target)
    except Exception as e:
        raise HTTPException(502, f"AI 定位失败：{e}")
    return {"path": str(p), "target": target, "boxes": boxes}


class BboxVlBatch(BaseModel):
    paths: list
    target: str = None
    mode: str = "preview"          # preview | apply
    policy: str = "fill_empty"     # fill_empty | append | overwrite
    max_preview: int = 50
    think: bool = None


@router.post("/bbox/vl/batch")
def bbox_vl_batch(b: BboxVlBatch):
    if not b.paths:
        raise HTTPException(400, "paths 为空")
    if b.mode not in ("preview", "apply"):
        raise HTTPException(400, f"未知 mode：{b.mode}")
    if b.policy not in ("fill_empty", "append", "overwrite"):
        raise HTTPException(400, f"未知 policy：{b.policy}")
    cfg = config.load()
    target = _vl_target(cfg, b.target)
    if not LLAMA.is_ready():
        raise HTTPException(400, LLAMA.not_ready_message())
    think, max_tokens = _vl_generation(cfg, b.think)
    job = jobs.JM.create("bbox_vl_batch", len(b.paths))
    threading.Thread(
        target=jobs.run_bbox_vl_job,
        args=(job, [library.clean_path(p) for p in b.paths], target, b.mode,
              b.policy, max(1, min(200, b.max_preview)), max_tokens, think),
        daemon=True,
    ).start()
    return {"job_id": job.id, "total": len(b.paths)}


# ---------- YOLO 数据集导出 ----------

class ExportYolo(BaseModel):
    folder: str
    include_vl: bool = False


@router.post("/export/yolo")
def export_yolo(b: ExportYolo):
    folder = Path(library.clean_path(b.folder))
    if not folder.is_dir():
        raise HTTPException(400, f"目录不存在：{folder}")
    entries, classes_global = [], set()
    vl_skipped = 0
    for p in sorted(folder.iterdir()):
        if not p.is_file() or p.suffix.lower() not in library.IMAGE_EXTS:
            continue
        d = bboxio.read_bboxes(str(p))
        if not d or not d.get("boxes"):
            continue
        if not b.include_vl:
            kept = []
            for bx in d["boxes"]:
                if bx.get("source") == "vl":
                    vl_skipped += 1
                    continue
                kept.append(bx)
            if not kept:
                continue
            d = {"classes": d.get("classes", []), "boxes": kept}
        entries.append((p, d))
        classes = d.get("classes", [])
        for bx in d["boxes"]:
            ci = bx.get("cls", -1)
            if 0 <= ci < len(classes):
                classes_global.add(str(classes[ci]))
    if not entries:
        msg = "该文件夹下没有带识别框的图片"
        if vl_skipped:
            msg += "（仅存在 VL 粗框，可勾选「包含 VL 粗框」后再导出）"
        raise HTTPException(400, msg)
    class_list = sorted(classes_global)
    idx = {c: i for i, c in enumerate(class_list)}

    out = folder / "yolo_export"
    images_dir = out / "images" / "train"
    labels_dir = out / "labels" / "train"
    images_dir.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)

    copied, dropped_boxes = 0, 0
    for p, d in entries:
        dest = images_dir / p.name
        if not dest.exists():
            shutil.copy2(p, dest)
        lines = []
        for bx in d["boxes"]:
            name = d["classes"][bx["cls"]] if 0 <= bx["cls"] < len(d["classes"]) else None
            if name is None or name not in idx:
                dropped_boxes += 1
                continue
            lines.append(f"{idx[name]} {bx['x']:.6f} {bx['y']:.6f} "
                         f"{bx['w']:.6f} {bx['h']:.6f}")
        (labels_dir / (p.stem + ".txt")).write_text("\n".join(lines), encoding="utf-8")
        copied += 1

    (out / "classes.txt").write_text("\n".join(class_list), encoding="utf-8")
    yaml_text = "\n".join(
        [f"path: {out.resolve()}", "train: images/train", "val: images/train", "names:"]
        + [f"  {i}: {c}" for i, c in enumerate(class_list)])
    (out / "dataset.yaml").write_text(yaml_text, encoding="utf-8")
    return {"copied": copied, "classes": class_list, "dropped_boxes": dropped_boxes,
            "vl_skipped": vl_skipped, "out": str(out)}


@router.get("/job/{jid}")
def job_status(jid: str):
    job = jobs.JM.get(jid)
    if job is None:
        raise HTTPException(404, "任务不存在")
    return job.to_dict()

@router.get("/job/{jid}/previews")
def job_previews(jid: str, offset: Annotated[int, Query(ge=0)] = 0,
                 limit: Annotated[int, Query(ge=1)] = 20):
    review = _job_review(jid)
    limit = min(limit, 100)
    return {"job_id": jid, "offset": offset, "limit": limit, **review.page(offset, limit)}


@router.post("/job/{jid}/cancel")
def job_cancel(jid: str, b: EmptyBody = None):
    job = jobs.JM.get(jid)
    if job is None:
        raise HTTPException(404, "任务不存在")
    job.cancel = True
    return {"ok": True}
