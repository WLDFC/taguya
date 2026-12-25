"""GGUF 推理：管理 llama-server 子进程（Vulkan / CUDA 预编译版均可），OpenAI 兼容调用。

模型目录 models/gguf/*.gguf；mmproj 文件（文件名含 mmproj）自动配对到同目录主模型。

加载进度：llama-server 的日志只有阶段标记、没有总量百分比，/health 在加载期间返回 503。
进度条 = 日志阶段标记定下限 + 阶段内按耗时估算推进；耗时参考该模型上一次加载的各阶段实测值
（data/gguf_load_history.json），首次加载按文件大小粗估。
"""
import base64
import io
import json
import math
import re
import subprocess
import threading
import time
from pathlib import Path

from PIL import Image, ImageOps

from .config import DATA_DIR, MODELS_DIR, ROOT, load as load_config

BIN_DIR = ROOT / "bin" / "llama"
GGUF_DIR = MODELS_DIR / "gguf"
HISTORY_PATH = DATA_DIR / "gguf_load_history.json"
PORT = 8123
DEFAULT_CTX = 8192
MIN_CTX = 512
MAX_CTX = 131072

# 阶段标记（日志子串）→ 进入该阶段时的进度（%）。措辞随 llama.cpp 版本可能变化：
# 某个标记没匹配到时进度仍按时间推进，只是少了那一级跳变。
_MARKS = [
    (re.compile(r"loading model"), 8),             # 开始读模型文件（最耗时的一段）
    (re.compile(r"threadpool init"), 72),          # 主模型载入完成
    (re.compile(r"loaded multimodal model"), 94),  # 视觉模块（mmproj）载入完成
    (re.compile(r"model loaded"), 98),             # 上下文初始化完成，等待服务就绪
]
_BOUNDS = [0, 8, 72, 94, 98, 99]  # 阶段序号 0-4 的起止进度；最后一个上界留给 /health 通过
_STAGE_TEXT = ["启动推理引擎", "读取模型文件并载入显存",
               "加载视觉模块", "初始化推理上下文", "启动推理服务"]
_STAGE_TEXT_NO_MM = "初始化推理上下文"  # 没有 mmproj 时"视觉模块"这一段不存在
# 引擎错误行：<时间戳> E <内容>
_ERR_LINE = re.compile(r"^\s*[\d.]+\s+E\s+(.+)$")


def extra_paths() -> list:
    """config.json 里用户添加的额外 GGUF 模型路径（目录或单个 .gguf 文件）。"""
    try:
        raw = (load_config().get("gguf") or {}).get("extra_paths") or []
    except Exception:
        return []
    return [str(Path(x.strip())) for x in raw if isinstance(x, str) and x.strip()]


class LlamaServer:
    def __init__(self):
        self._lock = threading.RLock()      # 进程启停互斥
        self._plock = threading.Lock()      # 进度字段：日志线程写、状态查询读
        self.proc = None
        self.model_name = None
        self.log_tail = []
        self.state = "stopped"              # stopped | loading | ready | error
        self.error = None                   # 最近一次失败原因
        self.load_seconds = None            # 最近一次成功加载的总耗时
        self._t0 = None                     # 开始加载的时刻（monotonic）
        self._marks = []                    # [(时刻, 阶段序号 1-4)]
        self._expect = [1.0] * 5            # 各阶段预计耗时（秒），开始加载时固定
        self._has_mmproj = False
        self._model_file = None

    def log(self, line: str):
        self.log_tail.append(line.rstrip())
        self.log_tail = self.log_tail[-60:]

    def exe(self):
        exe = BIN_DIR / "llama-server.exe"
        return str(exe) if exe.exists() else None

    @staticmethod
    def ctx_size() -> int:
        """当前配置的上下文长度；启动 llama-server 时读取，改动下次加载生效。"""
        try:
            ctx = int((load_config().get("gguf") or {}).get("ctx") or DEFAULT_CTX)
        except (TypeError, ValueError):
            ctx = DEFAULT_CTX
        return max(MIN_CTX, min(MAX_CTX, ctx))

    @staticmethod
    def gpu_layers() -> int:
        """GPU 卸载层数（-ngl）；默认 99 表示全部卸载到 GPU。"""
        try:
            n = int((load_config().get("gguf") or {}).get("n_gpu_layers", 99))
        except (TypeError, ValueError):
            n = 99
        return max(0, min(999, n))

    @staticmethod
    def threads() -> int:
        """CPU 线程数（-t）；0 表示使用 llama.cpp 自动值。"""
        try:
            n = int((load_config().get("gguf") or {}).get("threads", 0) or 0)
        except (TypeError, ValueError):
            n = 0
        return max(0, min(64, n))

    def list_models(self) -> list:
        """列出 GGUF 模型。

        推荐布局：models/gguf/<模型名>/ 放该模型的主 .gguf 和 mmproj 文件，
        文件夹名即模型名，mmproj 只在同一文件夹内配对，避免多个模型互相串。
        同时兼容旧布局：直接放在 models/gguf/ 根目录的 .gguf 文件。
        额外路径来自 config.json 的 gguf.extra_paths：目录或单个 .gguf 文件，
        扫描规则与 models/gguf 相同，external=True 便于界面区分来源。
        """
        out, seen = [], set()

        def add(name: str, files: list, mmprojs: list, *, unique: bool = False,
                external: bool = False):
            if not files:
                return
            if unique:  # 外部路径与本地重名时追加序号，避免互相遮蔽
                base, i = name, 2
                while name in seen:
                    name = f"{base} ({i})"
                    i += 1
            elif name in seen:
                return
            model = sorted(files)[0]
            mm = sorted(mmprojs)[0] if mmprojs else None
            seen.add(name)
            out.append({"name": name, "model": str(model),
                        "mmproj": str(mm) if mm else None,
                        "external": external})

        def scan_root(root: Path, *, external: bool = False):
            if not root.exists():
                return
            if root.is_file():
                if root.suffix.lower() == ".gguf" and "mmproj" not in root.name.lower():
                    mmprojs = [p for p in root.parent.glob("*.gguf")
                               if "mmproj" in p.name.lower()]
                    add(root.stem, [root], mmprojs, unique=external, external=external)
                return
            if not root.is_dir():
                return
            # 1) 每个子文件夹 = 一个模型（推荐布局）
            for d in sorted(p for p in root.iterdir() if p.is_dir()):
                files = [p for p in d.glob("*.gguf") if "mmproj" not in p.name.lower()]
                mmprojs = [p for p in d.glob("*.gguf") if "mmproj" in p.name.lower()]
                # 分片模型以首片作为加载入口（llama-server 会自动加载其余分片）
                first = sorted(p for p in files if "-00001-of-" in p.name)
                if first:
                    chosen = [first[0]]
                elif files:
                    chosen = [sorted(files)[0]]
                else:
                    chosen = []
                add(d.name, chosen, mmprojs, unique=external, external=external)
            # 2) 兼容旧的平铺文件：文件名作为模型名（分片模型只取首片）
            root_files = [p for p in root.glob("*.gguf")
                          if "mmproj" not in p.name.lower()
                          and ("-00001-of-" in p.name or "-of-" not in p.name)]
            root_mmprojs = [p for p in root.glob("*.gguf") if "mmproj" in p.name.lower()]
            for m in sorted(root_files):
                stem = re.sub(r"-\d{5}-of-\d{5}$", "", m.stem)
                add(stem, [m], root_mmprojs, unique=external, external=external)

        # 1) 项目本地 models/gguf
        scan_root(GGUF_DIR)
        # 2) 用户添加的额外路径（磁盘未挂载等不可访问时跳过，不影响本地模型）
        local = GGUF_DIR.resolve() if GGUF_DIR.exists() else None
        for path in extra_paths():
            root = Path(path)
            try:
                if local is not None and root.exists() and root.resolve() == local:
                    continue
                scan_root(root, external=True)
            except OSError:
                continue
        return out

    # ---------- 状态 ----------

    def is_alive(self) -> bool:
        """llama-server 进程是否存活（含加载中）。"""
        proc = self.proc
        if proc is not None and proc.poll() is None:
            return True
        if proc is not None:  # 进程已退出
            self.log("llama-server 进程已退出")
            self.proc = None
            self._fail("llama-server 进程异常退出", from_log=True)
        return False

    def is_ready(self) -> bool:
        """模型加载完成，可以推理。"""
        return self.state == "ready" and self.is_alive()

    def not_ready_message(self) -> str:
        if self.state == "loading":
            return f"GGUF 模型正在加载（{self._progress():.0f}%），请稍候"
        if self.state == "error":
            return f"GGUF 模型加载失败：{self.error}"
        return "GGUF 模型未启动，请先在模型管理中加载"

    def vision_error(self):
        """当前加载的模型不能处理图片时返回原因，否则返回 None。"""
        if self._has_mmproj:
            return None
        return (f"当前 GGUF 模型「{self.model_name}」不支持图片输入（缺少 mmproj 视觉模块），"
                "请在模型管理中切换带「含视觉」标记的模型")

    def status(self) -> dict:
        alive = self.is_alive()  # 进程已退出的话这里会把状态改成 error
        loading = self.state == "loading"
        return {
            "exe": self.exe(),
            "running": alive,                    # 进程存活（含加载中）
            "ready": self.state == "ready" and alive,
            "state": self.state,
            "model": self.model_name if (alive or self.state == "loading") else None,
            "has_mmproj": bool(self._has_mmproj),  # 是否含视觉模块（支持图片输入）
            "progress": self._progress() if loading else (100.0 if self.state == "ready" else 0.0),
            "stage": self._stage_text() if loading else "",
            "elapsed": round(time.monotonic() - self._t0, 1) if (loading and self._t0) else None,
            "eta": self._eta() if loading else None,
            "slow": loading and self._is_slow(),
            "error": self.error,
            "load_seconds": self.load_seconds if self.state == "ready" else None,
            "port": PORT,
            "n_gpu_layers": self.gpu_layers(),
            "threads": self.threads(),
            "models": self.list_models(),
            "extra_paths": extra_paths(),
            "log_tail": self.log_tail[-8:],
        }

    def _progress(self) -> float:
        with self._plock:
            if self._t0 is None:
                return 0.0
            now = time.monotonic()
            t_mark, idx = self._marks[-1] if self._marks else (self._t0, 0)
            lo, hi = _BOUNDS[idx], _BOUNDS[idx + 1]
            # 阶段内按预计耗时渐近推进，最多到本阶段上限的 95%
            tau = max(0.5, self._expect[idx]) / 3
            p = lo + (hi - lo) * 0.95 * (1 - math.exp(-(now - t_mark) / tau))
            # 整体耗时曲线兜底：标记全没匹配上（引擎改了日志措辞）时进度条也不停
            p = max(p, 60.0 * (1 - math.exp(-(now - self._t0) / (sum(self._expect) / 2))))
            return round(min(p, 99.0), 1)

    def _eta(self):
        with self._plock:
            if self._t0 is None:
                return None
            now = time.monotonic()
            t_mark, idx = self._marks[-1] if self._marks else (self._t0, 0)
            left = max(0.0, self._expect[idx] - (now - t_mark))
            return round(left + sum(self._expect[idx + 1:]), 1)

    def _is_slow(self) -> bool:
        """当前阶段或总体明显超出预计耗时：这时不再报"预计还需"，避免卡在一个数字上。"""
        with self._plock:
            now = time.monotonic()
            t_mark, idx = self._marks[-1] if self._marks else (self._t0, 0)
            return (now - t_mark > self._expect[idx] * 2 + 5
                    or now - self._t0 > sum(self._expect) * 2 + 5)

    def _stage_text(self) -> str:
        with self._plock:
            idx = self._marks[-1][1] if self._marks else 0
        return _STAGE_TEXT_NO_MM if (idx == 2 and not self._has_mmproj) else _STAGE_TEXT[idx]

    def _track(self, line: str):
        """日志线程：按阶段标记推进进度。"""
        with self._plock:
            if self.state != "loading":
                return
            done = self._marks[-1][1] if self._marks else 0
            for i in range(done, len(_MARKS)):
                if _MARKS[i][0].search(line):
                    self._marks.append((time.monotonic(), i + 1))
                    break

    def _fail(self, msg: str, from_log: bool = False):
        """记录失败原因。from_log=True 时附带引擎自己打印的最后一条错误行，方便直接看到原因。"""
        with self._plock:
            if self.state not in ("loading", "ready"):
                return  # 加载途中被 stop() 取消，或已经记录过失败
            if from_log:
                # 引擎收尾时还会再打一行笼统的 "failed to load model"，取最近几条错误行里最具体（最长）的那条
                errs = [m.group(1).strip() for line in self.log_tail if (m := _ERR_LINE.match(line))]
                if errs:
                    msg += "：" + max(errs[-5:], key=len)[:160]
            self.state = "error"
            self.error = msg

    # ---------- 启停 ----------

    def mark_loading(self, name: str):
        """接口里同步置为"加载中"，避免前端在后台线程跑起来之前轮询到 stopped。"""
        with self._lock:
            if self.is_alive() and self.model_name == name and self.state in ("loading", "ready"):
                return
            with self._plock:
                self.state = "loading"
                self.error = None
                self._t0 = time.monotonic()
                self._marks = []
                self._expect = [1.0] * 5
            self.model_name = name

    def _begin(self, target: dict):
        """进入加载态，并固定本次各阶段的预计耗时。"""
        model_file = Path(target["model"])
        mm_file = Path(target["mmproj"]) if target["mmproj"] else None
        recent = self._history().get(model_file.name, {}).get("recent") or []
        # 冷盘首次读取和热缓存能差十倍，取最近几次里最快的一次作基准：
        # 热加载时预计准确，冷加载时由 _is_slow() 提示"比平时慢"
        best = min((r for r in recent if len(r.get("durations", [])) == 5),
                   key=lambda r: sum(r["durations"]), default=None)
        with self._plock:
            self.state = "loading"
            self.error = None
            self._t0 = time.monotonic()
            self._marks = []
            self._model_file = model_file
            self._has_mmproj = mm_file is not None
            if best:
                self._expect = [max(0.5, float(x)) for x in best["durations"]]
            else:
                # 首次加载没有参考：按文件大小和约 300 MB/s 的读取速度粗估
                size = model_file.stat().st_size / 1e6 if model_file.exists() else 0.0
                mm = mm_file.stat().st_size / 1e6 if mm_file and mm_file.exists() else 0.0
                self._expect = [1.0, 4.0 + size / 300, 2.0 + mm / 300, 1.0, 1.0]

    def _ready(self):
        with self._plock:
            now = time.monotonic()
            pts = [(self._t0, 0)] + self._marks + [(now, 5)]
            durations = [0.0] * 5
            for (t_from, stage), (t_to, _) in zip(pts, pts[1:]):
                durations[stage] += t_to - t_from
            self.state = "ready"
            self.error = None
            self.load_seconds = round(now - self._t0, 1)
        self._save_history(durations)

    def _spawn(self, name: str):
        """启动/切换进程（持锁）。请求的模型已在加载或已就绪时返回 None。"""
        with self._lock:
            if self.is_alive() and self.model_name == name and self.state in ("loading", "ready"):
                return None
            if self.is_alive():
                self.stop()
            exe = self.exe()
            if not exe:
                raise FileNotFoundError(
                    "未找到 bin/llama/llama-server.exe，请先在模型管理页下载引擎")
            target = next((x for x in self.list_models()
                           if x["name"] == name or Path(x["model"]).name == name), None)
            if not target:
                raise FileNotFoundError(
                    f"GGUF 模型不存在：{name}（models/gguf/ 及额外路径下未找到）")
            cmd = [exe, "-m", target["model"], "--port", str(PORT),
                   "--host", "127.0.0.1", "-ngl", str(self.gpu_layers()),
                   "-c", str(self.ctx_size()), "--no-webui"]
            threads = self.threads()
            if threads > 0:
                cmd += ["-t", str(threads)]
            if target["mmproj"]:
                cmd += ["--mmproj", target["mmproj"]]
            self.log("启动: " + " ".join(cmd))
            self._begin(target)
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace", cwd=str(BIN_DIR))
            self.model_name = name
            threading.Thread(target=self._pump_log, args=(self.proc,), daemon=True).start()
            return self.proc

    def start(self, name: str):
        """启动/切换 GGUF 模型（阻塞直至健康检查通过，建议后台线程调用）。"""
        import requests
        try:
            proc = self._spawn(name)
        except Exception as e:
            self._fail(f"启动失败：{e}")
            raise
        if proc is None:
            return
        deadline = time.time() + 240
        while time.time() < deadline:
            if proc is not self.proc or self.state != "loading":  # 加载途中被 stop() 取消
                return
            if proc.poll() is not None:
                self._fail("llama-server 启动失败", from_log=True)
                return
            try:
                if requests.get(f"http://127.0.0.1:{PORT}/health", timeout=2).ok:
                    self._ready()
                    return
            except Exception:
                pass
            time.sleep(1)
        self._timed_out(proc)

    def _pump_log(self, proc):
        try:
            for line in proc.stdout:
                self.log(line)
                self._track(line)
        except Exception:
            pass

    @staticmethod
    def _terminate(proc):
        """结束引擎进程（已是退出状态则什么都不做）。"""
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except Exception:
                proc.kill()

    def _timed_out(self, proc):
        """健康检查超时：记为失败并结束进程，不留一个占着显存却不可用的引擎。"""
        self._fail("llama-server 健康检查超时（240 秒），详见下方日志")
        self._terminate(proc)

    def stop(self):
        with self._lock:
            self._terminate(self.proc)
            self.proc = None
            self.model_name = None
            with self._plock:
                self.state = "stopped"
                self.error = None
                self._marks = []

    # ---------- 加载耗时记录（供进度估算） ----------

    def _history(self) -> dict:
        try:
            return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_history(self, durations: list):
        data = self._history()
        name = self._model_file.name
        recent = data.get(name, {}).get("recent", [])
        recent.insert(0, {
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "durations": [round(d, 2) for d in durations],
            "total": round(sum(durations), 1),
        })
        data[name] = {"recent": recent[:5]}
        try:
            HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
            HISTORY_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
        except Exception as e:
            self.log(f"写入加载耗时记录失败：{e}")

    # ---------- 推理 ----------

    def chat(self, prompt: str, image_path=None, system=None,
             max_tokens=400, temperature=0.7, enable_thinking: bool = False) -> str:
        import requests
        if not self.is_ready():
            raise RuntimeError(self.not_ready_message())
        if image_path:
            err = self.vision_error()
            if err:
                raise RuntimeError(err)
        content = []
        if image_path:
            img = ImageOps.exif_transpose(Image.open(image_path).convert("RGB"))
            img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=90)
            b64 = base64.b64encode(buf.getvalue()).decode()
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        content.append({"type": "text", "text": prompt})
        messages = ([{"role": "system", "content": system}] if system else []) \
            + [{"role": "user", "content": content}]

        def _ask(max_tok: int, think: bool):
            r = requests.post(
                f"http://127.0.0.1:{PORT}/v1/chat/completions",
                json={"messages": messages, "max_tokens": max_tok,
                      "temperature": temperature,
                      # 部分模型（LFM3-VL / Qwen3 等）模板支持思考模式：
                      # enable_thinking=True 时先输出 reasoning_content 再输出正文；
                      # 不识别该变量的模板会忽略此参数。
                      "chat_template_kwargs": {"enable_thinking": bool(think)}},
                timeout=300,
            )
            try:
                r.raise_for_status()
            except requests.HTTPError as e:
                # 把引擎返回的具体原因透出，避免只看到笼统的 "500 Server Error"
                detail = ""
                try:
                    err = (r.json().get("error") or {})
                    detail = (err.get("message") if isinstance(err, dict) else str(err)) or ""
                except Exception:
                    detail = (r.text or "").strip()[:200]
                raise RuntimeError(f"llama-server 返回 {r.status_code}：{detail or e}") from e
            data = r.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            return (msg.get("content") or "").strip(), choice, msg, data

        text, choice, msg, data = _ask(max_tokens, enable_thinking)
        if not text and enable_thinking:
            # 思考过程把 max_tokens 耗尽时正文为空：先按上下文余量扩大预算重试，
            # 仍失败则关闭思考兜底，避免大模型/长思考图片直接报错。
            try:
                ctx = self.ctx_size()
            except Exception:
                ctx = 8192
            usage = data.get("usage") or {}
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            available = ctx - prompt_tokens - 128 if prompt_tokens > 0 else ctx - 1024
            bigger = min(max(max_tokens, 512) * 2, max(256, available), 8192)
            if bigger >= max_tokens + 256:
                self.log(f"思考输出被截断，自动将 max_tokens 从 {max_tokens} 提高到 {bigger} 重试")
                text, choice, msg, data = _ask(bigger, True)
            if not text:
                self.log("思考仍耗尽预算，改用不思考模式重试")
                text, choice, msg, data = _ask(min(max_tokens, 2048), False)
        if not text:
            # 空输出绝不能当成有效描述写进 txt：明确报错，保留原有内容
            reason = choice.get("finish_reason") or "unknown"
            detail = "，内容仅在思考过程（reasoning_content）里" if msg.get("reasoning_content") else ""
            raise RuntimeError(f"模型返回空内容（finish_reason={reason}{detail}）")
        return text


LLAMA = LlamaServer()
