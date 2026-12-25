"""WD14 批量预览快照及按快照写入。"""
import hashlib
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import tags as tagsio


class ReviewStateError(Exception):
    """预览或选中行的状态不允许此次应用。"""


class ReviewConflict(Exception):
    """预览后的图片或标签文件变更。"""


def image_state(stat):
    return stat.st_mtime_ns, stat.st_size


def tag_digest(raw):
    return None if raw is None else hashlib.sha256(raw).hexdigest()


@dataclass
class PreviewRow:
    row_id: str
    path: str
    name: str
    before: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    error: str = None
    image_state: tuple = None
    txt_exists: bool = None
    txt_hash: str = None

    def capture(self, stat):
        self.image_state = image_state(stat)
        with tagsio.WRITE_LOCK:
            raw = tagsio.read_tag_bytes(self.path)
            self.before = [] if raw is None else tagsio.parse_tags(raw, self.path)
            self.txt_exists = raw is not None
            self.txt_hash = tag_digest(raw)

    def to_dict(self, applied):
        return {"row_id": self.row_id, "path": self.path, "name": self.name,
                "before": self.before, "tags": self.tags, "error": self.error,
                "applied": applied, "selectable": self.error is None and not applied}


class ReviewSnapshot:
    def __init__(self, policy, model, gen_th, char_th, exclude_rating, keep_underscores):
        self.policy = policy
        self.model = model
        self.pick_args = (gen_th, char_th, exclude_rating, keep_underscores)
        self.rows = []
        self.by_id = {}
        self.submitted = set()
        self.lock = threading.Lock()

    def add(self, row):
        self.rows.append(row)
        self.by_id[row.row_id] = row

    def page(self, offset, limit):
        with self.lock:
            return {"total": len(self.rows), "policy": self.policy, "model": self.model,
                    "items": [row.to_dict(row.row_id in self.submitted)
                              for row in self.rows[offset:offset + limit]]}

    def reserve(self, items):
        """先校验全部项目，再一次性标记，避免并发重复提交。"""
        if not items:
            raise ValueError("items 为空")
        with self.lock:
            seen, selected = set(), []
            for row_id, removed_tags in items:
                if row_id in seen:
                    raise ValueError(f"重复的行：{row_id}")
                seen.add(row_id)
                row = self.by_id.get(row_id)
                if row is None or row.error is not None:
                    raise ValueError(f"不可选择的预览行：{row_id}")
                removed = set(removed_tags)
                if len(removed) != len(removed_tags):
                    raise ValueError(f"重复的删除标签：{row_id}")
                if removed.difference(t["name"] for t in row.tags):
                    raise ValueError(f"包含预览候选之外的删除标签：{row_id}")
                selected.append((row, [t["name"] for t in row.tags if t["name"] not in removed]))
            if seen & self.submitted:
                raise ReviewStateError("选中的行已提交审阅，请刷新预览")
            self.submitted.update(seen)
            return selected

    def release(self, selected):
        with self.lock:
            self.submitted.difference_update(row.row_id for row, _ in selected)


def _verify_files(row):
    try:
        stat = Path(row.path).stat()
    except (FileNotFoundError, NotADirectoryError) as e:
        raise ReviewConflict("图片已移走或删除") from e
    if image_state(stat) != row.image_state:
        raise ReviewConflict("图片自预览后已变化")
    try:
        raw = tagsio.read_tag_bytes(row.path)
    except IsADirectoryError as e:
        raise ReviewConflict("标签文件已变化") from e
    if (raw is not None) != row.txt_exists or tag_digest(raw) != row.txt_hash:
        raise ReviewConflict("标签文件自预览后已变化")
    return raw


def _apply_row(row, names, policy):
    with tagsio.WRITE_LOCK:
        _verify_files(row)
        if policy == "fill_empty" and row.before:
            return "skipped", "图片已有标签"
        if policy == "append":
            if not names:
                return "skipped", "没有新标签可追加"
            tagsio.append_caption(row.path, ", ".join(names),
                                  before_replace=lambda: _verify_files(row))
            return "written", ""
        tagsio.write_tags(row.path, names, before_replace=lambda: _verify_files(row),
                          layout="comma")
        return "written", ""


def run_apply(job, review_job_id, review, selected):
    outcomes, conflicts = [], []
    counts = {"written": 0, "skipped": 0, "conflict": 0, "error": 0}
    for row, names in selected:
        if job.cancel:
            break
        try:
            status, message = _apply_row(row, names, review.policy)
        except ReviewConflict as e:
            status, message = "conflict", str(e)
            conflicts.append({"row_id": row.row_id, "path": row.path, "error": message})
        except Exception as e:
            status, message = "error", str(e)
            job.errors.append(f"{row.name}: {message}")
        counts[status] += 1
        outcomes.append({"row_id": row.row_id, "status": status, "message": message})
        job.done = len(outcomes)
    review.release(selected[job.done:])
    job.finish({"mode": "apply", "written": counts["written"], "skipped": counts["skipped"],
                "conflicts": conflicts, "conflict_count": counts["conflict"],
                "errors": counts["error"], "outcomes": outcomes,
                "review_job_id": review_job_id},
               "cancelled" if job.done < job.total else "done")
