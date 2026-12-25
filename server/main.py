"""应用入口：FastAPI + 静态前端 + 启动时自动打开浏览器。

启动方式（见 启动.bat）：
    venv\\Scripts\\python.exe -m uvicorn server.main:app --host 127.0.0.1 --port 8765
"""
import os
import threading
import webbrowser
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from . import config
from .api import router

PORT = 8765


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 服务就绪后自动打开浏览器（TAGGER_NO_BROWSER=1 可关闭，供测试使用）
    if not os.environ.get("TAGGER_NO_BROWSER"):
        threading.Timer(1.5, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    config.ensure_dirs()
    yield


app = FastAPI(title="Taguya", lifespan=lifespan)
app.include_router(router)


class _NoCacheHTML(BaseHTTPMiddleware):
    """前端页面与脚本强制协商缓存：文件变了浏览器立刻拿到新版（本地工具，不再被改版后的旧缓存坑）。"""

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        p = request.url.path
        if p == "/" or p.startswith("/static"):
            response.headers["Cache-Control"] = "no-cache"
        return response


app.add_middleware(_NoCacheHTML)

web_dir = config.ROOT / "web"
app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")


@app.get("/")
def index():
    """首页：动态注入静态资源版本号（mtime），文件一变 URL 即变，彻底杜绝浏览器旧缓存。"""
    html_path = web_dir / "index.html"
    html = html_path.read_text(encoding="utf-8")
    v = int(max((web_dir / "app.js").stat().st_mtime,
                (web_dir / "style.css").stat().st_mtime,
                html_path.stat().st_mtime))
    html = html.replace('src="/static/app.js"', f'src="/static/app.js?v={v}"')
    html = html.replace('href="/static/style.css"', f'href="/static/style.css?v={v}"')
    return Response(content=html, media_type="text/html",
                    headers={"Cache-Control": "no-cache"})
