"""翻译体系：离线 booru-zh 词典 / 微软（Edge 免费通道）/ 谷歌（gtx）。

provider 取值：
  dict         仅离线词典（词典缺失的标签保留原文）
  dict_ms      词典优先，缺失走微软
  dict_google  词典优先，缺失走谷歌
  ms           仅微软
  google       仅谷歌
"""
import csv
import threading
import time
from urllib.parse import urlsplit

from .config import MODELS_DIR

DICT_DIR = MODELS_DIR / "dict"

MS_AUTH_URL = "https://edge.microsoft.com/translate/auth"
MS_API_URL = "https://api.cognitive.microsofttranslator.com/translate"
GOOGLE_URL = "https://translate.googleapis.com/translate_a/single"
# 在线翻译引擎的固定主机白名单。发请求前逐个校验：只放行 https 且主机在名单内的地址，
# 其余（含 localhost、环回、内网和保留地址）一律拒绝，防止请求被引向别处。
ALLOWED_HOSTS = frozenset({
    "edge.microsoft.com",
    "api.cognitive.microsofttranslator.com",
    "translate.googleapis.com",
})


def _checked_url(url: str) -> str:
    """请求前的地址校验：只放行 https + 白名单主机。"""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host not in ALLOWED_HOSTS:
        raise RuntimeError(f"拒绝请求白名单之外的地址：{url}")
    return url


class DictTranslator:
    """离线词典：models/dict/*.csv，要求表头包含 tag 与 zh 列（也兼容 en,zh 两列无表头格式）。"""

    def __init__(self):
        self._lock = threading.RLock()
        self._map = {}

    def reload(self) -> int:
        with self._lock:
            m = {}
            if DICT_DIR.exists():
                for f in sorted(DICT_DIR.glob("*.csv")):
                    try:
                        with open(f, encoding="utf-8-sig") as fh:
                            reader = csv.DictReader(fh)
                            cols = {c.lower().strip() for c in (reader.fieldnames or [])}
                            if "tag" in cols and "zh" in cols:
                                for row in reader:
                                    en = (row.get("tag") or "").strip().lower()
                                    zh = (row.get("zh") or "").strip()
                                    if en and zh:
                                        m.setdefault(en, zh)
                            else:
                                fh.seek(0)
                                for line in fh:  # 无表头 en,zh 两列格式
                                    line = line.rstrip("\r\n")
                                    if "," in line:
                                        en, zh = line.split(",", 1)
                                        en, zh = en.strip(), zh.strip()
                                        if en and zh:
                                            m.setdefault(en.lower(), zh)
                    except Exception:
                        continue
            self._map = m
            return len(m)

    def size(self) -> int:
        return len(self._map)

    def translate(self, texts, src="en", dst="zh-CN"):
        with self._lock:
            return [self._map.get(t.strip().lower()) for t in texts]


class MSTranslator:
    """微软翻译。优先 Azure 官方 Key（config.translator.ms_key）；
    未配置 Key 时尝试 Edge 免费通道（2026 起微软已逐步下线，失败给出明确提示）。"""

    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")

    def __init__(self):
        self._lock = threading.Lock()
        self._token = None
        self._token_time = 0.0

    def _edge_auth(self) -> bool:
        import requests
        try:
            r = requests.get(_checked_url(MS_AUTH_URL), timeout=15, headers={"User-Agent": self.UA})
            t = r.text.strip() if r.ok else ""
            if r.ok and t.count(".") == 2 and len(t) > 100:  # JWT 特征
                self._token, self._token_time = t, time.time()
                return True
        except Exception:
            pass
        return False

    def _call_api(self, chunk, src, dst, headers):
        import requests
        r = requests.post(
            _checked_url(MS_API_URL),
            params={"api-version": "3.0", "from": src, "to": dst},
            json=[{"Text": t} for t in chunk],
            headers=headers, timeout=30,
        )
        if r.status_code == 401:
            raise RuntimeError("微软翻译鉴权失败（401）：请检查 Azure Key / 区域设置")
        r.raise_for_status()
        return [item["translations"][0]["text"] for item in r.json()]

    def translate(self, texts, src="en", dst="zh-CN"):
        from .config import load as cfg_load
        cfg = cfg_load().get("translator", {})
        key = (cfg.get("ms_key") or "").strip()
        region = (cfg.get("ms_region") or "global").strip()
        out = []
        for i in range(0, len(texts), 50):
            chunk = texts[i:i + 50]
            if key:
                headers = {"Ocp-Apim-Subscription-Key": key}
                if region and region.lower() != "global":
                    headers["Ocp-Apim-Subscription-Region"] = region
                out.extend(self._call_api(chunk, src, dst, headers))
                continue
            # 无 Key：尝试 Edge 免费通道
            with self._lock:
                if not self._token or time.time() - self._token_time > 480:
                    if not self._edge_auth():
                        raise RuntimeError(
                            "微软免费通道已失效（微软调整了接口）。"
                            "请在配置中填入 Azure 翻译 Key（每月免费 200 万字符），"
                            "或改用离线词典/谷歌引擎。")
                token = self._token
            headers = {"Authorization": f"Bearer {token}"}
            try:
                out.extend(self._call_api(chunk, src, dst, headers))
            except RuntimeError as e:
                if "401" in str(e):
                    with self._lock:
                        self._token = None
                    if not self._edge_auth():
                        raise RuntimeError("微软免费通道已失效，请填入 Azure Key 或更换引擎")
                    token = self._token
                    out.extend(self._call_api(chunk, src, dst,
                                              {"Authorization": f"Bearer {token}"}))
                else:
                    raise
        return out


class GoogleTranslator:
    """谷歌翻译（gtx 免费接口，国内直连可达但常限流，需代理时更稳；遵循系统代理环境变量）。"""

    def _one(self, q, src, dst):
        import requests
        last = None
        for attempt in range(3):  # 429 限流退避重试
            r = requests.get(_checked_url(GOOGLE_URL), params={
                "client": "gtx", "sl": src, "tl": dst, "dt": "t", "q": q,
            }, timeout=30)
            if r.status_code == 429:
                last = r
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            return "".join(seg[0] for seg in r.json()[0] if seg and seg[0])
        raise RuntimeError("谷歌翻译限流（429），请稍后重试或配置代理")

    def translate(self, texts, src="en", dst="zh-CN"):
        try:
            joined = "\n".join(texts)
            segs = self._one(joined, src, dst)
            parts = segs.split("\n")
            if len(parts) == len(texts):
                return parts
        except RuntimeError:
            pass
        return [self._one(t, src, dst) for t in texts]  # 拼接解析不对齐时逐条兜底


_DICT = DictTranslator()
_MS = MSTranslator()
_GOOGLE = GoogleTranslator()


def dict_status() -> dict:
    return {"entries": _DICT.size(), "dir": str(DICT_DIR)}


def reload_dict() -> int:
    return _DICT.reload()


def ensure_dict():
    if not _DICT.size():
        _DICT.reload()


def _llm_translate(texts: list, src="en", dst="zh-CN") -> list:
    """本地 GGUF LLM 翻译（需先启动 GGUF 模型）。"""
    from .gguf import LLAMA
    if not LLAMA.is_alive():
        raise RuntimeError("GGUF 模型未启动，无法使用本地 LLM 翻译")
    joined = "\n".join(texts)
    prompt = (
        "Translate each line below into Simplified Chinese. "
        "Context: these are Danbooru/anime image tags, not sentences; use the usual Chinese tag wording "
        "(e.g. solo = 单人, 1girl = 1个女孩, long hair = 长发). "
        "Keep character names, artist names, series names, and made-up trigger words unchanged. "
        "Output ONLY the translations, one per line, same order, same line count. "
        "Do not add numbering or explanations.\n\n" + joined)
    out = LLAMA.chat(prompt, max_tokens=max(200, len(texts) * 40 + 100),
                     temperature=0.2)
    lines = [l.strip() for l in out.split("\n") if l.strip()]
    if len(lines) == len(texts):
        return lines
    # 行数不对齐时逐条兜底
    return [LLAMA.chat(f"Translate to Simplified Chinese, output only the translation:\n\n{t}",
                       max_tokens=200, temperature=0.2) for t in texts]


def translate_texts(texts: list, provider: str = "dict") -> list:
    """返回与 texts 等长结果；词典缺失处为 None（由调用方决定保留原文或走在线回退）。"""
    ensure_dict()
    if provider == "llm":
        return _llm_translate(texts)
    if provider.startswith("dict"):
        result = _DICT.translate(texts)
        fallback = provider[5:] if len(provider) > 4 else None
        missing = [i for i, v in enumerate(result) if not v]
        if missing and fallback:
            online = _MS if fallback == "ms" else _GOOGLE
            got = online.translate([texts[i] for i in missing])
            for i, g in zip(missing, got):
                result[i] = g
        return result
    engine = _MS if provider == "ms" else _GOOGLE
    return engine.translate(texts)
