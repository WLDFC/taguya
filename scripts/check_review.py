"""WD14 审阅集成检查；--serve 可用隔离数据启动浏览器验收服务。"""
import argparse
from contextlib import ExitStack
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def wait_job(client, job_id):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        response = client.get(f"/api/job/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError(f"Task timed out: {job_id}")


def check(client, folder, backup, fake_pick):
    paths = [str(p) for p in sorted(folder.glob("*.png"))]
    originals = {p: Path(p).with_suffix(".txt").read_bytes() for p in paths}
    body = {"paths": paths, "model": "review-test", "mode": "preview", "policy": "overwrite"}
    response = client.post("/api/tagger/batch", json=body)
    assert response.status_code == 200, response.text
    jid = response.json()["job_id"]
    job = wait_job(client, jid)
    assert job["status"] == "done" and job["done"] == 60, job
    assert job["result"]["review_total"] == 60
    assert len(job["result"]["previews"]) <= 50
    pages = [client.get(f"/api/job/{jid}/previews?offset={offset}&limit=20").json()
             for offset in (0, 20, 40)]
    rows = [row for page in pages for row in page["items"]]
    assert len(rows) == 60 and len({r["row_id"] for r in rows}) == 60
    assert all(Path(p).with_suffix(".txt").read_bytes() == raw for p, raw in originals.items())
    assert client.get(f"/api/job/{jid}/previews?offset=-1").status_code == 422
    assert client.get(f"/api/job/{jid}/previews?limit=0").status_code == 422
    assert client.get("/api/job/missing/previews").status_code == 404
    fake_pick.side_effect = AssertionError("Apply must not run inference")
    chosen = rows[:9] + [rows[55]]
    items = [{"row_id": row["row_id"], "removed_tags": ["blue_eyes"]} for row in chosen]
    assert client.post("/api/tagger/apply_review", json={"job_id": jid, "items": [items[0], items[0]]}).status_code == 400
    assert client.post("/api/tagger/apply_review", json={"job_id": jid, "items": [{"row_id": rows[0]["row_id"], "removed_tags": ["not_a_candidate"]}]}).status_code == 400
    response = client.post("/api/tagger/apply_review", json={"job_id": jid, "items": items})
    assert response.status_code == 200, response.text
    applied = wait_job(client, response.json()["job_id"])
    assert applied["result"]["written"] == 10 and applied["result"]["errors"] == 0, applied
    assert applied["result"]["conflict_count"] == 0
    selected_paths = {row["path"] for row in chosen}
    for row in rows:
        txt = Path(row["path"]).with_suffix(".txt")
        if row["path"] in selected_paths:
            expected = ", ".join(t["name"] for t in row["tags"] if t["name"] != "blue_eyes")
            assert txt.read_text(encoding="utf-8") == expected
        else:
            assert txt.read_bytes() == originals[row["path"]]
    assert len(list(backup.rglob("*.txt"))) == 10
    assert client.post("/api/tagger/apply_review", json={"job_id": jid, "items": [items[0]]}).status_code == 409
    conflict = rows[10]
    changed = Path(conflict["path"]).with_suffix(".txt")
    changed.write_text("external edit", encoding="utf-8")
    response = client.post("/api/tagger/apply_review", json={"job_id": jid, "items": [{"row_id": conflict["row_id"], "removed_tags": []}]})
    result = wait_job(client, response.json()["job_id"])["result"]
    assert result["conflict_count"] == 1 and result["written"] == 0, result
    assert changed.read_text(encoding="utf-8") == "external edit"
    assert fake_pick.call_count == 60
    print("REVIEW_HTTP_60_ROWS_10_WRITES_OK", flush=True)
    print("PAGINATION_CANDIDATE_REMOVAL_BACKUP_DUPLICATE_CONFLICT_NO_REINFERENCE_OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    from server import config, library, tags, tagger_onnx, jobs
    from server.tagger_onnx import TAGGER
    from server.main import app
    from fastapi.testclient import TestClient

    with tempfile.TemporaryDirectory(prefix="tagger-review-") as tmp, ExitStack() as stack:
        data = Path(tmp)
        folder, cache, backup = data / "images", data / "cache", data / "backup"
        for path in (folder, cache / "thumbs", cache / "tagcache", backup):
            path.mkdir(parents=True, exist_ok=True)
        for i in range(60):
            path = folder / f"review_{i + 1:03d}.png"
            shutil.copyfile(ROOT / "data" / "testimg" / f"test_{i % 3 + 1:03d}.png", path)
            path.with_suffix(".txt").write_text(f"original_{i + 1}, keep", encoding="utf-8")
        for obj, name, value in (
            (config, "DATA_DIR", data), (config, "CACHE_DIR", cache),
            (config, "BACKUP_DIR", backup), (config, "CONFIG_PATH", data / "config.json"),
            (library, "CACHE_DIR", cache), (tags, "BACKUP_DIR", backup),
            (tagger_onnx, "CACHE_DIR", cache),
        ):
            stack.enter_context(patch.object(obj, name, value))
        config.save({"last_folder": str(folder), "tagger": {"model": "review-test"}})
        stack.enter_context(patch.dict("os.environ", {"TAGGER_NO_BROWSER": "1"}))
        stack.enter_context(patch.object(TAGGER, "loaded", return_value=True))
        stack.enter_context(patch.object(TAGGER, "load", return_value={"provider": "test"}))
        stack.enter_context(patch.object(TAGGER, "model_name", "review-test"))
        stack.enter_context(patch.object(TAGGER, "list_models", return_value=["review-test"]))

        def pick(path, model, pick_args, stat):
            return [{"name": "1girl", "score": 0.97}, {"name": "blue_eyes", "score": 0.81},
                    {"name": "test_tag_" + Path(path).stem[-3:], "score": 0.76}]

        fake_pick = stack.enter_context(patch.object(jobs, "pick_wd14", side_effect=pick))
        if args.serve:
            import uvicorn
            print(f"REVIEW_TEST_FOLDER={folder}", flush=True)
            print(f"REVIEW_TEST_URL=http://127.0.0.1:{args.port}", flush=True)
            uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
        else:
            with TestClient(app) as client:
                check(client, folder, backup, fake_pick)


if __name__ == "__main__":
    main()
