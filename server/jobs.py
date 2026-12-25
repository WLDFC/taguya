"""后台任务管理：批量打标等长任务在子线程执行，前端轮询进度。"""
import threading
import time
import uuid
from pathlib import Path


class Job:
    def __init__(self, jid, jtype, total):
        self.id = jid
        self.type = jtype
        self.total = total
        self.done = 0
        self.status = "running"  # running | done | error | cancelled
        self.errors = []
        self.message = ""
        self.result = None
        self.cancel = False
        self.created = time.time()
        self._review = None

    def finish(self, result, status="done", message=""):
        self.result = result
        self.message = message
        self.status = status

    def to_dict(self):
        status = self.status
        return {
            "id": self.id, "type": self.type, "total": self.total, "done": self.done,
            "status": status, "errors": self.errors[-20:], "message": self.message,
            "result": self.result if status != "running" else None,
        }

    def review_snapshot(self):
        from .tag_review import ReviewStateError

        if self.status != "done" or self._review is None:
            raise ReviewStateError("任务尚未完成或不是可审阅的 WD14 预览")
        return self._review


class JobManager:
    def __init__(self):
        self.jobs = {}
        self.lock = threading.Lock()

    def create(self, jtype, total) -> Job:
        job = Job(uuid.uuid4().hex[:12], jtype, total)
        with self.lock:
            self.jobs[job.id] = job
            # 只保留最近 50 个，优先清理已结束的
            if len(self.jobs) > 50:
                for k in [k for k, v in self.jobs.items() if v.status != "running"][:20]:
                    self.jobs.pop(k, None)
        return job

    def get(self, jid) -> Job:
        return self.jobs.get(jid)


JM = JobManager()


def pick_wd14(path, model, pick_args, stat):
    from . import tagger_onnx
    from .tag_review import image_state

    tagger = tagger_onnx.TAGGER
    # 模型和标签词表都是共享状态，保证整个推理及选标签都使用该任务的模型。
    with tagger._lock:
        if not tagger.loaded() or tagger.model_name != model:
            tagger.load(model)
        scores = tagger_onnx.load_score_cache(path, stat.st_mtime, model)
        if scores is None:
            scores = tagger.infer(path)
            if image_state(Path(path).stat()) != image_state(stat):
                raise ValueError("图片在推理期间发生变化")
            tagger_onnx.save_score_cache(path, stat.st_mtime, model, scores)
        return tagger.pick_tags(scores, *pick_args)


def inject_trigger_words(picked: list, words: list, pos: str = "front",
                         existing: list = None) -> list:
    """把用户触发词并入识别结果（去重）；existing 传入时跳过已存在的词（append 场景）。"""
    seen = {t["name"] for t in picked} | set(existing or [])
    add = []
    for w in words or []:
        w = str(w).strip()
        if w and w not in seen:
            seen.add(w)
            add.append({"name": w, "score": 1.0})
    return add + picked if pos == "front" else picked + add


def run_tag_job(job: Job, paths: list, model: str, gen_th: float, char_th: float,
                exclude_rating: bool, keep_underscores: bool,
                mode: str, policy: str, max_preview: int = 50,
                trigger_words: list = None, trigger_pos: str = "front"):
    """WD14 批量打标，preview 保留完整审阅快照，apply 直接写入。"""
    from . import tagger_onnx, tags as tagsio
    from .tag_review import PreviewRow, ReviewSnapshot, image_state

    pick_args = (gen_th, char_th, exclude_rating, keep_underscores)
    review = ReviewSnapshot(policy, model, *pick_args) if mode == "preview" else None
    job._review = review
    previews, written, skipped = [], 0, 0
    status = "done"
    try:
        tagger = tagger_onnx.TAGGER
        with tagger._lock:
            if not tagger.loaded() or tagger.model_name != model:
                tagger.load(model)
        for index, p in enumerate(paths):
            if job.cancel:
                status = "cancelled"
                break
            pp = Path(p)
            row = PreviewRow(str(index), p, pp.name) if review is not None else None
            try:
                stat = pp.stat()
                if row is not None:
                    row.capture(stat)
                picked = pick_wd14(p, model, review.pick_args if review else pick_args, stat)
                if trigger_words:
                    existing = (tagsio.read_tags(p) or []) if policy == "append" else None
                    picked = inject_trigger_words(picked, trigger_words, trigger_pos, existing)
                if row is not None:
                    if image_state(pp.stat()) != row.image_state:
                        raise ValueError("图片在预览期间发生变化")
                    row.tags = picked
                    if len(previews) < min(50, max_preview):
                        previews.append({"path": p, "name": pp.name, "tags": picked})
                else:
                    names = [t["name"] for t in picked]
                    with tagsio.WRITE_LOCK:
                        existing = tagsio.read_tags(p) or []
                        if policy == "fill_empty" and existing:
                            skipped += 1
                        elif policy == "append":
                            if not names:
                                skipped += 1
                            else:
                                tagsio.append_caption(p, ", ".join(names))
                                written += 1
                        else:
                            # 打标输出固定逗号分隔，不受编辑面板分割方式影响
                            tagsio.write_tags(p, names, layout="comma")
                            written += 1
            except Exception as e:
                message = str(e) or type(e).__name__
                if row is not None:
                    row.error = message
                job.errors.append(f"{pp.name}: {message}")
            if row is not None:
                review.add(row)
            job.done += 1
        result = {"written": written, "skipped": skipped, "previews": previews, "mode": mode}
        if review is not None:
            result.update(review_available=status == "done", review_total=len(review.rows),
                          review_policy=review.policy, review_model=review.model)
        job.finish(result, status)
    except Exception as e:
        job.finish(None, "error", str(e))


def run_detect_job(job: Job, paths: list, model: str, conf: float, iou: float,
                   mode: str, policy: str, max_preview: int = 50):
    """批量检测线程主体。mode: preview | apply；policy: fill_empty | overwrite。"""
    from . import bboxes as bboxio, detector_yolo

    detector = detector_yolo.DETECTOR
    previews, written, skipped = [], 0, 0
    try:
        if detector.model is None or detector.model_name != model:
            detector.load(model)
        for p in paths:
            if job.cancel:
                break
            try:
                found = detector.detect(p, conf, iou)
                if mode == "apply":
                    existing = bboxio.read_bboxes(p)
                    has_boxes = existing and existing.get("boxes")
                    if policy == "fill_empty" and has_boxes:
                        skipped += 1
                    else:
                        classes = sorted({b["cls_name"] for b in found})
                        idx = {c: i for i, c in enumerate(classes)}
                        data = {"classes": classes,
                                "boxes": [{**b, "cls": idx[b["cls_name"]]} for b in found]}
                        bboxio.write_bboxes(p, data)
                        written += 1
                elif len(previews) < max_preview:
                    previews.append({"path": p, "name": Path(p).name, "boxes": found})
            except Exception as e:
                job.errors.append(f"{Path(p).name}: {e}")
            job.done += 1
        job.finish({"written": written, "skipped": skipped, "previews": previews,
                    "mode": mode}, "cancelled" if job.done < job.total else "done")
    except Exception as e:
        job.finish(None, "error", str(e))


def run_bbox_vl_job(job: Job, paths: list, target: str, mode: str, policy: str,
                    max_preview: int = 50, max_tokens: int = 512,
                    enable_thinking: bool = False):
    """批量 AI 语义粗定位线程主体。mode: preview | apply；
    policy: fill_empty（仅无框图片）| append（追加）| overwrite（覆盖）。"""
    from . import bbox_vl
    from . import bboxes as bboxio
    from .gguf import LLAMA

    previews, written, skipped = [], 0, 0
    prompt = bbox_vl.build_prompt(target)
    try:
        for p in paths:
            if job.cancel:
                break
            try:
                text = LLAMA.chat(prompt, image_path=p, max_tokens=max_tokens,
                                  temperature=0.1, enable_thinking=enable_thinking)
                found = bbox_vl.parse_boxes(text, target)
                if mode == "apply":
                    existing = bboxio.read_bboxes(p)
                    has_boxes = bool(existing and existing.get("boxes"))
                    if not found:
                        # 没找到目标不覆盖/清空原有框，避免误伤
                        skipped += 1
                    elif policy == "fill_empty" and has_boxes:
                        skipped += 1
                    else:
                        data = (bbox_vl.merge_storage(existing, found)
                                if policy == "append" and existing
                                else bbox_vl.build_storage(found))
                        bboxio.write_bboxes(p, data)
                        written += 1
                elif len(previews) < max_preview:
                    previews.append({"path": p, "name": Path(p).name, "boxes": found})
            except Exception as e:
                job.errors.append(f"{Path(p).name}: {e}")
            job.done += 1
        job.finish({"written": written, "skipped": skipped, "previews": previews,
                    "mode": mode}, "cancelled" if job.done < job.total else "done")
    except Exception as e:
        job.finish(None, "error", str(e))


def run_localized_describe_job(job: Job, paths: list, prompt: str, mode: str,
                               policy: str, max_preview: int = 50,
                               vl_max_tokens: int = 2048, desc_max_tokens: int = 2048,
                               enable_thinking: bool = False, save_bbox: bool = False,
                               vl_prompt: str = ""):
    """批量「AI 定位引导视觉描述」线程主体。

    每张图：GGUF 先识别目标 bbox（可选合并写入 bbox.json，source=vl）→
    把目标与大致方位作为参考生成自然语言描述 → 预览或按策略写入标签。
    mode: preview | apply；policy: fill_empty | overwrite | append。
    """
    from . import bbox_vl
    from . import bboxes as bboxio
    from . import tags as tagsio
    from .gguf import LLAMA

    written, skipped, boxes_saved, previews, errors = 0, 0, 0, [], []
    boxes_map = {}
    try:
        loc_prompt = bbox_vl.resolve_prompt(vl_prompt)
        for p in paths:
            if job.cancel:
                break
            try:
                loc_text = LLAMA.chat(loc_prompt, image_path=p,
                                      max_tokens=vl_max_tokens, temperature=0.1,
                                      enable_thinking=enable_thinking)
                found = bbox_vl.parse_boxes(loc_text, "")
                if mode == "apply":
                    boxes_map[p] = found
                guided = bbox_vl.build_guided_prompt(prompt, found)
                caption = (LLAMA.chat(guided, image_path=p,
                                      max_tokens=desc_max_tokens, temperature=0.7,
                                      enable_thinking=enable_thinking) or "").strip()
                if not caption:
                    raise ValueError("模型返回空描述，已跳过（保留原内容）")
                if mode == "apply":
                    with tagsio.WRITE_LOCK:
                        skip_here = (policy == "fill_empty"
                                     and bool(tagsio.read_tags(p) or []))
                        if not skip_here:
                            if policy == "append":
                                tagsio.append_caption(p, caption)
                            else:
                                tagsio.write_tags(p, [caption])
                    if skip_here:
                        skipped += 1
                    else:
                        written += 1
                        if save_bbox and found:
                            existing = bboxio.read_bboxes(p)
                            bboxio.write_bboxes(p, bbox_vl.merge_storage(existing, found))
                            boxes_saved += 1
                elif len(previews) < max_preview:
                    previews.append({"path": p, "name": Path(p).name,
                                     "caption": caption, "boxes": found})
            except Exception as e:
                errors.append(f"{Path(p).name}: {e}")
            job.done += 1
        job.errors.extend(errors)
        job.finish({"written": written, "skipped": skipped,
                    "boxes_saved": boxes_saved, "previews": previews,
                    "boxes_map": boxes_map, "mode": mode},
                   "cancelled" if job.done < job.total else "done")
    except Exception as e:
        job.finish(None, "error", str(e))


def run_translate_job(job: Job, paths: list, provider: str, mode: str,
                      tr_mode: str = "append", max_preview: int = 50):
    """批量翻译线程主体。mode: preview | apply；tr_mode: append(中文追加) | replace(替换)。"""
    from . import tags as tagsio
    from . import translate

    written, skipped, previews = 0, 0, []
    try:
        for p in paths:
            if job.cancel:
                break
            try:
                pp = Path(p)
                tags = tagsio.read_tags(p) or []
                zh = translate.translate_texts(tags, provider) if tags else []
                if tr_mode == "replace":
                    new = [z if z else t for t, z in zip(tags, zh)]
                else:  # append：中文紧跟原标签，已存在的不重复
                    new = []
                    seen = set(tags)
                    for t, z in zip(tags, zh):
                        new.append(t)
                        if z and z not in seen:
                            new.append(z)
                            seen.add(z)
                if mode == "apply":
                    with tagsio.WRITE_LOCK:
                        if (tagsio.read_tags(p) or []) != tags:
                            raise ValueError("标签在翻译期间发生变化")
                        if new != tags:
                            tagsio.backup_tags(p)
                            tagsio.write_tags(p, new)
                            written += 1
                        else:
                            skipped += 1
                elif len(previews) < max_preview:
                    previews.append({"path": p, "name": pp.name,
                                     "before": tags[:40], "after": new[:40]})
            except Exception as e:
                job.errors.append(f"{Path(p).name}: {e}")
            job.done += 1
        job.finish({"written": written, "skipped": skipped, "previews": previews,
                    "mode": mode}, "cancelled" if job.done < job.total else "done")
    except Exception as e:
        job.finish(None, "error", str(e))


def run_describe_job(job: Job, paths: list, engine: str, prompt: str,
                     mode: str, policy: str, max_preview: int = 50,
                     max_tokens: int = 2048, enable_thinking: bool = True):
    """批量视觉描述线程主体。engine: gguf | hf；mode: preview | apply；
    policy: fill_empty | overwrite | append。描述文本作为整行 caption 写入标签 txt。"""
    from . import tags as tagsio
    from .gguf import LLAMA

    def _caption(p):
        if engine == "gguf":
            return LLAMA.chat(prompt, image_path=p, max_tokens=max_tokens,
                              enable_thinking=enable_thinking)
        from .caption_hf import CAPTIONER
        return CAPTIONER.caption(p)  # BLIP 无条件生成，Florence-2 用自身任务 token

    written, skipped, previews = 0, 0, []
    try:
        for p in paths:
            if job.cancel:
                break
            try:
                pp = Path(p)
                caption = (_caption(p) or "").strip()
                if not caption:
                    raise ValueError("模型返回空描述，已跳过（保留原内容）")
                if mode == "apply":
                    with tagsio.WRITE_LOCK:
                        if policy == "fill_empty" and (tagsio.read_tags(p) or []):
                            skipped += 1
                        elif policy == "append":
                            tagsio.append_caption(p, caption)
                            written += 1
                        else:
                            tagsio.write_tags(p, [caption])
                            written += 1
                elif len(previews) < max_preview:
                    previews.append({"path": p, "name": pp.name, "caption": caption})
            except Exception as e:
                job.errors.append(f"{Path(p).name}: {e}")
            job.done += 1
        job.finish({"written": written, "skipped": skipped, "previews": previews,
                    "mode": mode}, "cancelled" if job.done < job.total else "done")
    except Exception as e:
        job.finish(None, "error", str(e))
