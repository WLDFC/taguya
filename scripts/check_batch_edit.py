"""批量标签编辑（/api/tags/batch_edit）集成检查；--serve 起隔离服务供浏览器验收。"""
import argparse
from contextlib import ExitStack
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def txt_of(image: Path) -> str:
    return image.with_suffix(".txt").read_text(encoding="utf-8")


def make_images(folder: Path, prefix: str, count: int, tag_spec):
    """tag_spec(i) 返回标签列表；返回 None 表示不创建 txt。"""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(1, count + 1):
        p = folder / f"{prefix}_{i:02d}.png"
        shutil.copyfile(ROOT / "data" / "testimg" / f"test_{(i - 1) % 3 + 1:03d}.png", p)
        tags = tag_spec(i)
        if tags is not None:
            p.with_suffix(".txt").write_text(", ".join(tags), encoding="utf-8")
        paths.append(p)
    return paths


def check(client, data: Path):
    folder = data / "images"
    backup = data / "backup"

    # ---- common：交集替换 / 前置 / 未变化跳过 / 缺 txt 批量添加 ----
    c_paths = make_images(folder / "common", "edit_c", 6,
                          lambda i: ["common_a", "common_b", f"blue_{i}", f"solo_{i}"]
                          if i <= 5 else ["common_a", "only_6"])
    (folder / "common" / "edit_c_07.png").write_bytes(b"x")  # 有图无 txt
    r = client.post("/api/tags/batch_edit", json={
        "op": "common", "paths": [str(p) for p in c_paths[:5]],
        "common": ["common_a", "common_b"], "edited": ["edited_x"], "put_first": False})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["affected"] == 5 and d["changed"] == 5, d
    for i in range(1, 6):
        assert txt_of(folder / "common" / f"edit_c_{i:02d}.png") == f"blue_{i}, solo_{i}, edited_x"
    r = client.post("/api/tags/batch_edit", json={
        "op": "common", "paths": [str(c_paths[5])],
        "common": ["common_a"], "edited": ["head_1"], "put_first": True})
    assert txt_of(folder / "common" / "edit_c_06.png") == "head_1, only_6"
    # 未变化：重复应用相同内容 → changed=0
    r = client.post("/api/tags/batch_edit", json={
        "op": "common", "paths": [str(c_paths[0])],
        "common": ["common_a", "common_b"], "edited": ["edited_x"], "put_first": False})
    assert r.json()["changed"] == 0
    # 缺 txt 的图片：当作批量添加
    r = client.post("/api/tags/batch_edit", json={
        "op": "common", "paths": [str(folder / "common" / "edit_c_07.png")],
        "common": [], "edited": ["added_7"], "put_first": False})
    assert r.json()["changed"] == 1
    assert txt_of(folder / "common" / "edit_c_07.png") == "added_7"

    # ---- replace：each / selected / whole / 正则 / 校验 ----
    r_paths = make_images(folder / "replace", "edit_r", 4,
                          lambda i: [f"blue_{i}", f"Blue_Case_{i}", f"keep_{i}"])
    rp = [str(p) for p in r_paths]
    r = client.post("/api/tags/batch_edit", json={
        "op": "replace", "paths": rp, "search": "blue", "replace": "azure",
        "use_regex": False, "where": "each", "selected_tags": []})
    d = r.json()
    assert d["changed"] == 4, d
    assert txt_of(r_paths[0]) == "azure_1, Blue_Case_1, keep_1"  # 大小写敏感
    r = client.post("/api/tags/batch_edit", json={
        "op": "replace", "paths": rp, "search": "azure", "replace": "BLUE",
        "use_regex": False, "where": "selected", "selected_tags": ["azure_1", "azure_2"]})
    assert r.json()["changed"] == 2
    assert txt_of(r_paths[0]) == "BLUE_1, Blue_Case_1, keep_1"  # 只在选中标签文本内替换
    assert txt_of(r_paths[1]) == "BLUE_2, Blue_Case_2, keep_2"
    r = client.post("/api/tags/batch_edit", json={
        "op": "replace", "paths": rp, "search": r", Blue_Case_\d", "replace": "",
        "use_regex": True, "where": "whole", "selected_tags": []})
    assert r.json()["changed"] == 4
    assert txt_of(r_paths[0]) == "BLUE_1, keep_1"
    r = client.post("/api/tags/batch_edit", json={
        "op": "replace", "paths": rp, "search": r"^keep_\d$", "replace": "kept",
        "use_regex": True, "where": "each", "selected_tags": []})
    assert txt_of(r_paths[0]) == "BLUE_1, kept"
    assert client.post("/api/tags/batch_edit", json={
        "op": "replace", "paths": rp, "search": "(", "replace": "",
        "use_regex": True, "where": "each"}).status_code == 400
    assert client.post("/api/tags/batch_edit", json={
        "op": "replace", "paths": rp, "search": "", "replace": "x",
        "where": "each"}).status_code == 400
    assert client.post("/api/tags/batch_edit", json={
        "op": "replace", "paths": rp, "search": "a", "replace": "b",
        "where": "selected", "selected_tags": []}).status_code == 400

    # ---- remove：exact（含中文逗号）/ contains / regex ----
    x_paths = make_images(folder / "remove", "edit_x", 3,
                          lambda i: [f"solo_{i}", f"Noise{i}", f"TAG{i}"])
    xp = [str(p) for p in x_paths]
    r = client.post("/api/tags/batch_edit", json={
        "op": "remove", "paths": xp, "remove_mode": "exact",
        "value": "solo_1，solo_2"})
    assert r.json()["changed"] == 2  # x3 的 solo_3 不在目标里，未变化
    assert txt_of(x_paths[0]) == "Noise1, TAG1"
    assert txt_of(x_paths[2]) == "solo_3, Noise3, TAG3"
    r = client.post("/api/tags/batch_edit", json={
        "op": "remove", "paths": xp, "remove_mode": "contains", "value": "noise"})
    assert r.json()["changed"] == 3  # 不分大小写
    r = client.post("/api/tags/batch_edit", json={
        "op": "remove", "paths": xp, "remove_mode": "regex", "value": r"^TAG\d$"})
    assert r.json()["changed"] == 3
    assert txt_of(x_paths[0]) == ""
    assert client.post("/api/tags/batch_edit", json={
        "op": "remove", "paths": xp, "remove_mode": "regex", "value": "["}).status_code == 400
    assert client.post("/api/tags/batch_edit", json={
        "op": "remove", "paths": xp, "remove_mode": "exact", "value": "  "}).status_code == 400
    assert client.post("/api/tags/batch_edit", json={
        "op": "nope", "paths": xp}).status_code == 400

    # ---- 直接写入：无备份、无撤销清单 ----
    assert not list(backup.rglob("*.txt")), "不应创建备份"
    assert not (data / "last_batch_op.json").exists(), "不应写撤销清单"
    print("BATCH_EDIT_COMMON_REPLACE_REMOVE_OK", flush=True)
    print("NO_BACKUP_NO_MANIFEST_VALIDATION_400_OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    from server import api as api_module
    from server import config, library, tags, tagger_onnx
    from server.main import app
    from fastapi.testclient import TestClient

    with tempfile.TemporaryDirectory(prefix="tagger-batchedit-") as tmp, ExitStack() as stack:
        data = Path(tmp)
        folder, cache, backup = data / "images", data / "cache", data / "backup"
        for path in (folder, cache / "thumbs", cache / "tagcache", backup):
            path.mkdir(parents=True, exist_ok=True)
        for obj, name, value in (
            (config, "DATA_DIR", data), (config, "CACHE_DIR", cache),
            (config, "BACKUP_DIR", backup), (config, "CONFIG_PATH", data / "config.json"),
            (library, "CACHE_DIR", cache), (tags, "BACKUP_DIR", backup),
            (tagger_onnx, "CACHE_DIR", cache),
            (api_module, "UNDO_MANIFEST", data / "last_batch_op.json"),
        ):
            stack.enter_context(patch.object(obj, name, value))
        config.save({"last_folder": str(folder)})
        if args.serve:
            import uvicorn
            ui_folder = data / "ui_images"
            make_images(ui_folder, "ui", 12,
                        lambda i: ["common_a", "common_b", f"blue_{i}", f"solo_{i}"]
                        if i % 4 else None)  # 每 4 张缺 1 张 txt，演示批量添加
            print(f"BATCHEDIT_TEST_FOLDER={ui_folder}", flush=True)
            print(f"BATCHEDIT_TEST_URL=http://127.0.0.1:{args.port}", flush=True)
            uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
        else:
            with TestClient(app) as client:
                check(client, data)


if __name__ == "__main__":
    main()
