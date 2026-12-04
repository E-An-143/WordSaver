from dataclasses import asdict
from hmac import compare_digest
from time import monotonic
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from python_multipart.exceptions import MultipartParseError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.adapters.system_fonts import installed_font_families, preferred_font_families
from app.api.jobs import MAX_FILES, MAX_UPLOAD_TOTAL
from app.core.settings import FontSelectionError, configure, defaults_for_fonts
from app.core.sniffer import DocumentError
from app.schemas.models import CleanupRequest, WashRequest

router = APIRouter(prefix="/api")
_MAX_BODY = MAX_UPLOAD_TOTAL + 128 * 1024
_BATCH_SIZE_MESSAGE = "每次导入的文件总大小不能超过 72 MB。"


class MemoryUploadParser(MultiPartParser):
    # The ASGI stream is bounded below, so uploads never roll over to an
    # unowned system temporary file before arriving in the task sandbox.
    spool_max_size = _MAX_BODY + 1


def _authorized(request: Request) -> bool:
    app = request.app
    cookie = request.cookies.get(app.state.cookie_name, "")
    if not compare_digest(cookie.encode(), app.state.token.encode()):
        return False
    if request.method == "GET":
        return True
    token = request.headers.get("x-docxwash-token", "")
    return compare_digest(token.encode(), app.state.token.encode())


@router.post("/pulse")
async def pulse(request: Request):
    request.app.state.last_seen = monotonic()
    request.app.state.frontend_ready.set()
    return Response(status_code=204)


@router.get("/config")
def config():
    families = installed_font_families()
    rules = defaults_for_fonts(families)
    font_families = sorted(families.values(), key=str.casefold)
    chinese, western = preferred_font_families()
    font_choices = {}
    for key, preferred, default in (
        ("east_asia_font", chinese, rules.east_asia_font),
        ("western_font", western, rules.western_font),
    ):
        font_choices[key] = sorted(
            font_families, key=lambda name: (name.casefold() not in preferred, name != default),
        )
    return {
        "rules": asdict(rules),
        "font_families": font_families,
        "font_choices": font_choices,
        "max_files": MAX_FILES,
        "max_upload_bytes": MAX_UPLOAD_TOTAL,
    }


@router.post("/inspect")
async def inspect(request: Request):
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise HTTPException(415, "请选择要导入的 Word 文档。")
    length = request.headers.get("content-length")
    if length and (not length.isdecimal() or int(length) > _MAX_BODY):
        raise HTTPException(413, _BATCH_SIZE_MESSAGE)

    async def bounded_stream():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > _MAX_BODY:
                raise HTTPException(413, _BATCH_SIZE_MESSAGE)
            yield chunk

    async with request.app.state.upload_lock:
        try:
            form = await MemoryUploadParser(
                request.headers, bounded_stream(), max_files=MAX_FILES, max_fields=0
            ).parse()
        except (MultiPartException, MultipartParseError) as exc:
            raise HTTPException(400, "无法读取所选文件。每次最多导入 12 个 Word 文档。") from exc
        try:
            entries = form.multi_items()
            uploads = [value for name, value in entries if name in {"files", "file"} and isinstance(value, UploadFile)]
            if not uploads or len(uploads) != len(entries):
                raise HTTPException(400, "请至少选择一个 Word 文档。")
            if sum(upload.size or 0 for upload in uploads) > MAX_UPLOAD_TOTAL:
                raise HTTPException(413, _BATCH_SIZE_MESSAGE)
            return await run_in_threadpool(request.app.state.jobs.inspect, uploads)
        finally:
            await form.close()


@router.post("/wash")
def wash(body: WashRequest, request: Request):
    try:
        rules = configure(body, installed_font_families())
        return request.app.state.jobs.wash(body.inspection_id, rules)
    except FontSelectionError as exc:
        raise HTTPException(422, str(exc)) from exc
    except DocumentError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/download/{job_id}")
def download(job_id: str, request: Request, kind: Literal["export", "report"] = "export"):
    result = request.app.state.jobs.read_result(job_id, kind)
    if result is None:
        raise HTTPException(404, "此导出文件已被清除或替换，请重新整理文档后再导出。")
    name, data, mime = result
    fallback = "wash_report.html" if kind == "report" else ("DocxWash_cleaned.zip" if mime == "application/zip" else "DocxWash_cleaned.docx")
    return Response(
        data, media_type=mime,
        headers={"Content-Disposition": f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"},
    )


@router.post("/cleanup")
async def cleanup(body: CleanupRequest, request: Request, background: BackgroundTasks):
    async with request.app.state.upload_lock:
        await run_in_threadpool(request.app.state.jobs.cleanup)
    if body.close and request.app.state.request_exit is not None:
        background.add_task(request.app.state.request_exit)
    return {"cleared": True, "closing": body.close}
