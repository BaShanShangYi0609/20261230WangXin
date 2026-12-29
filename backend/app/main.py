"""FastAPI 入口：CORS、路由注册、统一错误体、启动时建库建目录。"""
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .config import PROJECT_ROOT, settings
from .db import init_db
from .errors import ApiError
from .routers import (
    ai,
    assets,
    chat,
    diagrams,
    documents,
    exports,
    generate,
    images,
    meta,
    nodes,
    notes,
    qa,
    textbooks,
    trees,
)
from .services.storage import ensure_dirs


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_dirs()
    init_db()
    yield


app = FastAPI(title="解析文件 API", version=__version__, lifespan=lifespan)

_origins = ["*"] if settings.cors_origins.strip() == "*" else [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(meta.router)
app.include_router(documents.router)
app.include_router(nodes.router)
app.include_router(assets.router)
app.include_router(images.router)
app.include_router(textbooks.router)
app.include_router(generate.router)
app.include_router(chat.router)
app.include_router(ai.router)
app.include_router(exports.router)
app.include_router(diagrams.router)
app.include_router(trees.router)
app.include_router(notes.router)
app.include_router(qa.router)

# 静态资源：mermaid.min.js（预览/打印页的流程图渲染用）
_static_dir = Path(__file__).resolve().parent / "static"
if _static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")


# 阶段 5：同一个 8010 端口也托管前端正式构建产物（先用 frontend 的 npm run build 生成 dist）。
# API / 文档 / OpenAPI 路由都在上面先注册；这里只处理前端静态文件和 SPA 的客户端路由回退。
_frontend_dist = (PROJECT_ROOT / "frontend" / "dist").resolve()
_frontend_index = _frontend_dist / "index.html"


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend(full_path: str):
    if full_path in ("api", "static") or full_path.startswith(("api/", "static/")):
        raise StarletteHTTPException(status_code=404, detail="Not Found")
    if not _frontend_index.is_file():
        raise StarletteHTTPException(
            status_code=404,
            detail="前端尚未构建：请在 frontend 目录执行 npm run build，或使用项目根目录的 start.ps1。",
        )
    candidate = None
    if full_path:
        try:
            candidate = (_frontend_dist / full_path).resolve()
            candidate.relative_to(_frontend_dist)
        except (OSError, ValueError):
            candidate = None
        if candidate is not None and candidate.is_file():
            headers = {"Cache-Control": "no-cache"} if candidate.name in ("sw.js", "manifest.webmanifest") else None
            return FileResponse(candidate, headers=headers)
        # 只在「看起来是页面路由」时回退到 index.html；缺失的 .js/.css/图标应明确 404。
        if Path(full_path).suffix:
            raise StarletteHTTPException(status_code=404, detail="Not Found")
    return FileResponse(_frontend_index, headers={"Cache-Control": "no-cache"})


@app.exception_handler(ApiError)
async def _handle_api_error(_request, exc: ApiError):
    return JSONResponse(exc.to_dict(), status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def _handle_validation_error(_request, exc: RequestValidationError):
    errors = []
    for e in exc.errors()[:5]:
        loc = ".".join(str(x) for x in (e.get("loc") or []))
        errors.append({"loc": loc, "msg": str(e.get("msg") or "")})
    return JSONResponse(
        {"code": "VALIDATION_ERROR", "message": "请求参数不合法", "detail": {"errors": errors}},
        status_code=400,
    )


@app.exception_handler(StarletteHTTPException)
async def _handle_http_error(_request, exc: StarletteHTTPException):
    code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
    return JSONResponse({"code": code, "message": str(exc.detail), "detail": {}}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def _handle_unhandled(_request, _exc: Exception):
    return JSONResponse({"code": "INTERNAL_ERROR", "message": "服务器内部错误", "detail": {}}, status_code=500)
