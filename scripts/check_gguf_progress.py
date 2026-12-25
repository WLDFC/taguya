"""GGUF 加载进度验收：不启动真实引擎，用假进程 + 假时钟 + 模拟日志驱动状态机。

    venv\\Scripts\\python.exe scripts\\check_gguf_progress.py

覆盖：阶段标记与进度下限、进度单调且加载中不到 100%、预计剩余时间、历史耗时记录与复用、
引擎改了日志措辞时的兜底、纯文本模型（无 mmproj）、失败 / 取消 / 停止、并发读写。不改用户数据。
"""
import pathlib
import sys
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server.gguf as g  # noqa: E402

# 这份日志取自 llama.cpp build 12521 的默认输出（Qwen3-VL 8B + mmproj）
LOG = [
    "0.00.002.907 I srv  llama_server: initializing ...",
    "0.00.156.402 I srv  init_listene: The UI is disabled",
    "0.00.410.106 W srv  server_setup: security: no API key is set and CORS allows all origins",
    "0.00.476.643 I srv    load_model: loading model 'H:/x/demo-Q6_K.gguf'",
    "0.01.444.932 W load: control-looking token: 128247 '</s>' was not control-type; ...",
    "0.01.272.362 I cmn          init: llama threadpool init, n_threads = 6",
    "0.02.303.012 W load_hparams: Qwen-VL models require at minimum 1024 image tokens ...",
    "0.03.430.410 I srv    load_model: loaded multimodal model, 'H:/x/mmproj-demo-F16.gguf'",
    "0.03.707.566 I srv    load_model: initializing, n_slots = 4, n_ctx_slot = 512, kv_unified = 'true'",
    "0.03.712.856 I srv  server_run_i: model loaded",
    "0.03.712.868 I srv  server_on_li: listening on http://127.0.0.1:8124",
]
# 日志行号 → (阶段文案, 进度下限)
AFTER_MARK = {3: ("读取模型文件并载入显存", 8), 5: ("加载视觉模块", 72),
              7: ("初始化推理上下文", 94), 9: ("启动推理服务", 98)}


class FakeProc:
    """假的 llama-server 进程：一直存活，可以被 stop() 结束。"""

    def __init__(self):
        self.terminated = False

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.terminated = True


def main() -> int:
    fails = []

    def check(label, cond):
        if not cond:
            fails.append(label)

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ggufprog_"))
    g.HISTORY_PATH = tmp / "hist.json"
    model = tmp / "demo-Q6_K.gguf"
    model.write_bytes(b"\0" * (600 << 20))
    mmproj = tmp / "mmproj-demo-F16.gguf"
    mmproj.write_bytes(b"\0" * (100 << 20))
    target = {"name": "demo-Q6_K", "model": str(model), "mmproj": str(mmproj)}

    clock = [1000.0]
    g.time.monotonic = lambda: clock[0]  # 假时钟：只在本脚本进程内生效

    def fresh():
        s = g.LlamaServer()
        s.proc = FakeProc()
        return s

    try:
        s = g.LlamaServer()
        st = s.status()
        check("初始为 stopped", st["state"] == "stopped" and st["progress"] == 0 and not st["ready"])
        check("未启动提示", "未启动" in s.not_ready_message())

        s = g.LlamaServer()
        s.mark_loading("demo-Q6_K")   # 进程还没起来：状态和阶段文字也要有
        st = s.status()
        check("点击加载后立刻可见阶段文字和模型名", st["state"] == "loading" and st["stage"] == "启动推理引擎"
              and st["model"] == "demo-Q6_K" and st["progress"] < 8 and st["elapsed"] is not None and not st["ready"])

        s = fresh()
        s.mark_loading("demo-Q6_K")
        check("mark_loading 后为 loading", s.state == "loading")
        check("加载中提示含百分比", "正在加载" in s.not_ready_message() and "%" in s.not_ready_message())
        s._begin(target)
        check("首次加载按文件大小估算",
              abs(s._expect[1] - (4 + model.stat().st_size / 1e6 / 300)) < 1e-9
              and abs(s._expect[2] - (2 + mmproj.stat().st_size / 1e6 / 300)) < 1e-9)

        last, etas, trace = 0.0, [], []
        for n, line in enumerate(LOG):
            for _ in range(4):
                st = s.status()
                check(f"进度单调且加载中不到 100%（{st['progress']}%）",
                      st["progress"] >= last and st["progress"] <= 99.0)
                last = st["progress"]
                etas.append(st["eta"])
                clock[0] += 0.5
            s._track(line)
            trace.append(round(s.status()["progress"]))
            if n in AFTER_MARK:
                st = s.status()
                text, floor = AFTER_MARK[n]
                check(f"标记「{line[22:50]}…」后进度 ≥ {floor} 且阶段为「{text}」"
                      f"（实际 {st['progress']}%，{st['stage']}）",
                      st["progress"] >= floor and st["stage"] == text)
        st = s.status()
        check("加载中 running=True、ready=False", st["running"] and not st["ready"] and st["elapsed"] > 0)
        check("预计剩余时间始终有值且单调不增",
              all(x is not None for x in etas) and all(a >= b - 1e-6 for a, b in zip(etas, etas[1:])))

        s._ready()
        st = s.status()
        check("就绪后 progress=100、ready=True", st["progress"] == 100 and st["ready"] and st["state"] == "ready")
        hist = s._history()["demo-Q6_K.gguf"]["recent"][0]
        check("历史耗时写入 5 段且合计一致",
              len(hist.get("durations", [])) == 5 and abs(sum(hist["durations"]) - hist["total"]) < 0.11)

        s = fresh()
        s.mark_loading("demo-Q6_K")
        s._begin(target)
        check("再次加载沿用历史耗时",
              all(abs(a - max(0.5, b)) < 1e-9 for a, b in zip(s._expect, hist["durations"])))

        # 第二次加载慢了很多：基准仍取最近几次里最快的那次
        clock[0] += 100
        s._ready()
        slower = s._history()["demo-Q6_K.gguf"]["recent"]
        check("保留最近多次记录（新在前）", len(slower) == 2 and slower[1] == hist and slower[0]["total"] > hist["total"] * 2)
        s = fresh()
        s.mark_loading("demo-Q6_K")
        s._begin(target)
        check("基准取最快的一次", all(abs(a - max(0.5, b)) < 1e-9 for a, b in zip(s._expect, hist["durations"])))

        # 引擎改了日志措辞、标记一个都匹配不上：进度条不能停住，也不能到 100
        s2 = fresh()
        s2.mark_loading("demo-Q6_K")
        s2._begin(target)
        p0 = s2.status()["progress"]
        clock[0] += 8
        p1 = s2.status()["progress"]
        check(f"无任何标记时进度仍在推进（{p0:.1f}% → {p1:.1f}%）", p1 > p0 + 10)
        clock[0] += 600
        st = s2.status()
        check(f"加载很久也不到 100 且标记为偏慢（{st['progress']}%，slow={st['slow']}）",
              st["progress"] <= 99.0 and st["slow"])

        # 纯文本模型（无 mmproj）：视觉阶段的标记不会出现，后面的标记仍要识别
        s3 = fresh()
        s3.mark_loading("demo-Q6_K")
        s3._begin({**target, "mmproj": None})
        for line in (LOG[3], LOG[5], LOG[9]):
            s3._track(line)
        check("纯文本模型：跳过视觉阶段，后面的标记仍识别",
              [m[1] for m in s3._marks] == [1, 2, 4] and s3.status()["stage"] == "启动推理服务")

        # 某个阶段明显超出预计：标记为偏慢（界面据此不再显示"预计还需"）
        s5 = fresh()
        s5.mark_loading("demo-Q6_K")
        s5._begin(target)
        s5._track(LOG[3])
        s5._track(LOG[5])  # 进入"加载视觉模块"
        clock[0] += s5._expect[2]
        check("阶段耗时在预计范围内不算慢", s5.status()["slow"] is False)
        clock[0] += s5._expect[2] * 1.2 + 5.5
        check(f"阶段耗时明显超出预计 → slow（已用 {s5.status()['elapsed']} 秒）", s5.status()["slow"] is True)

        # 失败 / 取消 / 停止
        s2.log("0.02.421.999 I srv    load_model: loading model 'x.gguf'")
        s2.log("2.421.999 E load       failed to load model: tensor 'blk.0.attn_q.weight' has wrong shape")
        s2.log("2.465.999 E srv         failed to load model")
        s2._fail("llama-server 启动失败", from_log=True)
        err = s2.status()["error"]
        check("失败态与提示（附带引擎打印的错误行）", s2.state == "error" and err.startswith("llama-server 启动失败：")
              and "wrong shape" in err and "加载失败" in s2.not_ready_message())
        s6 = fresh()
        s6.mark_loading("demo-Q6_K")
        s6._fail("llama-server 启动失败", from_log=True)   # 日志里没有错误行：只保留通用提示
        check("无错误行时提示不带多余的冒号", s6.status()["error"] == "llama-server 启动失败")

        # 健康检查超时：记为失败，并且必须结束进程（不能留一个占显存却不可用的引擎）
        s7 = fresh()
        s7.mark_loading("demo-Q6_K")
        s7._begin(target)
        p7 = s7.proc  # status() 发现进程已退出会把 s7.proc 清空，所以先留个引用
        s7._timed_out(p7)
        check("超时 → error 且提示含「超时」", s7.state == "error" and "超时" in s7.status()["error"])
        check("超时后引擎进程被结束", p7.terminated)
        s2._fail("later")
        check("失败原因不被覆盖", s2.status()["error"].startswith("llama-server 启动失败"))
        s2.mark_loading("demo-Q6_K")
        s2.stop()
        check("加载中 stop → stopped 而非 error", s2.state == "stopped" and s2.status()["error"] is None)

        # 日志线程写、状态查询读：并发不死锁
        s4 = fresh()
        s4.mark_loading("demo-Q6_K")
        s4._begin(target)

        def writer():
            for line in LOG * 200:
                s4._track(line)

        t = threading.Thread(target=writer)
        t.start()
        while t.is_alive():
            s4.status()
        check("并发读写无死锁", not t.is_alive() and s4.state == "loading")

        print("首次加载进度轨迹（每条日志之后）:", trace)
        print("记录到的各阶段耗时:", hist.get("durations"), "合计", hist.get("total"), "秒")
    finally:
        for f in (model, mmproj):
            f.unlink()
        for f in tmp.iterdir():
            f.unlink()
        tmp.rmdir()

    if fails:
        print(f"\n未通过 {len(fails)} 项：")
        for f in fails:
            print("  FAIL", f)
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
