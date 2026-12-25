"""打标引擎 sanity check：对一张图片跑 WD14，打印 top 标签与实际使用的推理后端。

用法：
    venv\\Scripts\\python.exe scripts\\check_tagger.py <图片路径> [模型名]
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import config  # noqa: E402
from server.tagger_onnx import TAGGER  # noqa: E402


def main():
    img = sys.argv[1] if len(sys.argv) > 1 else None
    models = TAGGER.list_models()
    if not models:
        print("models/ 下没有可用模型，请先运行 scripts/download_model.py")
        sys.exit(1)
    model = sys.argv[2] if len(sys.argv) > 2 else models[0]
    if img is None:
        # 找一张测试图
        test_dir = config.DATA_DIR / "testimg"
        if test_dir.is_dir():
            cands = [p for p in test_dir.iterdir() if p.suffix.lower() in
                     {".jpg", ".png", ".webp"}]
            if cands:
                img = str(cands[0])
        if img is None:
            print("请指定图片路径：scripts/check_tagger.py <图片路径>")
            sys.exit(1)

    st = TAGGER.load(model)
    print(f"模型: {st['model']}  推理后端: {st['provider']}  输入尺寸: {TAGGER.size}")
    scores = TAGGER.infer(img)
    picked = TAGGER.pick_tags(scores)
    print(f"识别标签 {len(picked)} 个，前 15：")
    for t in picked[:15]:
        print(f"  {t['score']:.3f}  {t['name']}")
    if picked and picked[0]["score"] > 0.3:
        print("CHECK_OK（置信度分布正常）")
    else:
        print("CHECK_WARN：最高置信度过低，请人工确认标签是否合理")


if __name__ == "__main__":
    main()
