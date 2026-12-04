import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import re
import secrets
from threading import Event
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.jobs import JobStore
from app.api.routes import _authorized, router

STATIC = Path(__file__).resolve().parent / "static"
_LOOPBACK = re.compile(r"^(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?$")
_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)


def create_app(*, temp_dir=None, origin=None, request_exit=None):
    @asynccontextmanager
    async def lifespan(instance):
        instance.state.jobs = JobStore(temp_dir)
        instance.state.upload_lock = asyncio.Lock()
        try:
            yield
        finally:
            instance.state.jobs.close()

    app = FastAPI(
        title="DocxWash", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.token = secrets.token_hex(32)
    app.state.cookie_name = "docxwash_" + secrets.token_hex(6)
    app.state.last_seen = monotonic()
    app.state.frontend_ready = Event()
    app.state.request_exit = request_exit

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.headers.get("host", "")
        local_origin = f"http://{host}"
        supplied_origin = request.headers.get("origin")
        if (
            not _LOOPBACK.fullmatch(host)
            or (origin is not None and local_origin != origin)
            or (supplied_origin is not None and supplied_origin != local_origin)
            or request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}
        ):
            response = JSONResponse({"detail": "请在运行应用的这台电脑上打开 Word 格式整理。"}, 403)
        elif request.url.path.startswith("/api/") and not _authorized(request):
            response = JSONResponse({"detail": "当前页面已失效，请刷新页面或重新打开应用。"}, 403)
        else:
            response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "Content-Security-Policy": _CSP,
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        })
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_options(_request, _exc):
        return JSONResponse({"detail": "整理选项有误，请检查设置后重试。"}, 422)

    @app.get("/")
    def index():
        template = (STATIC / "index.html").read_text(encoding="utf-8")
        response = HTMLResponse(template.replace("__DOCXWASH_TOKEN__", app.state.token))
        response.set_cookie(app.state.cookie_name, app.state.token, httponly=True, samesite="strict", path="/api")
        return response

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.include_router(router)
    return app
