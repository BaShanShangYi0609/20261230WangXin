"""导出与渲染接口：
- POST /api/render/markdown         Markdown → 教材 HTML（前端 iframe 预览用，和导出/打印同一套 CSS）
- POST /api/export                  导出 HTML（pdf 走浏览器打印，这里返回 501 + print_url）
- GET  /api/exports/{id}/file       下载导出的 HTML
- GET  /api/textbooks/{id}/print    打印视图（带打印按钮，?autoprint=1 自动弹打印对话框）
"""
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import Document, Export, KnowledgeTree, Node, Textbook
from ..schemas import ExportOut, ExportReq, RenderOut, RenderReq
from ..services import storage
from ..services.exporter import TEMPLATES, clean_markdown, render_paper, render_print_view
from ..utils import now_iso, title_from_filename

router = APIRouter(prefix="/api", tags=["export"])

MAX_MARKDOWN_CHARS = 200_000


def _template_or_400(template: str | None) -> str:
    t = template or "biology"
    if t not in TEMPLATES:
        raise ApiError("VALIDATION_ERROR", f"template 只能是 {' / '.join(TEMPLATES)}", 400)
    return t


def _markdown_for_scope(db: Session, scope: str, target_id: int) -> tuple[str, str, dict]:
    """按导出范围取 Markdown：返回 (markdown, 标题, 关联 id 信息)。"""
    if scope == "textbook":
        tb = db.get(Textbook, target_id)
        if tb is None:
            raise ApiError("TEXTBOOK_NOT_FOUND", f"教材 {target_id} 不存在", 404)
        return clean_markdown(tb.markdown), tb.title, {"textbook_id": tb.id, "template": tb.template, "doc_id": tb.doc_id}
    if scope == "tree":
        tree = db.get(KnowledgeTree, target_id)
        if tree is None:
            raise ApiError("TREE_NOT_FOUND", f"知识树 {target_id} 不存在", 404)
        return clean_markdown(tree.markdown), tree.title, {
            "tree_id": tree.id,
            "template": "tree",
            "doc_id": tree.doc_id,
        }
    if scope == "node":
        node = db.get(Node, target_id)
        if node is None:
            raise ApiError("NODE_NOT_FOUND", f"节点 {target_id} 不存在", 404)
        return _subtree_markdown(db, node), node.title, {
            "node_id": node.id,
            "template": None,
            "doc_id": node.doc_id,
        }
    if scope == "document":
        doc = db.get(Document, target_id)
        if doc is None:
            raise ApiError("DOC_NOT_FOUND", f"文档 {target_id} 不存在", 404)
        rows = list(db.scalars(select(Node).where(Node.doc_id == doc.id).order_by(Node.sort_order, Node.id)))
        children: dict[int | None, list[Node]] = {}
        for row in rows:
            children.setdefault(row.parent_id, []).append(row)
        parts: list[str] = []
        for root in children.get(None, []):
            parts.append(_subtree_markdown(db, root, children=children))
        return "\n".join(parts).strip(), title_from_filename(doc.filename), {"node_id": None, "template": None, "doc_id": doc.id}
    raise ApiError("VALIDATION_ERROR", "scope 只能是 textbook / tree / node / document", 400)


def _subtree_markdown(
    db: Session,
    root: Node,
    *,
    children: dict[int | None, list[Node]] | None = None,
) -> str:
    """把 root 及其全部后代按先序输出为 Markdown，标题层级随深度递增。"""
    if children is None:
        rows = list(
            db.scalars(select(Node).where(Node.doc_id == root.doc_id).order_by(Node.sort_order, Node.id))
        )
        children = {}
        for row in rows:
            children.setdefault(row.parent_id, []).append(row)
    parts: list[str] = []
    stack: list[tuple[Node, int]] = [(root, 1)]
    seen: set[int] = set()
    while stack:
        node, level = stack.pop()
        if node.id in seen:
            continue
        seen.add(node.id)
        parts += [f"{'#' * min(level, 6)} {node.title}", ""]
        if node.content:
            parts += [node.content, ""]
        for child in reversed(children.get(node.id, [])):
            stack.append((child, level + 1))
    return "\n".join(parts).strip()


def _safe_filename(name: str, fallback: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name or "").strip(" ._")
    return (s or fallback)[:60]


@router.post("/render/markdown", response_model=RenderOut)
def render_markdown(payload: RenderReq):
    """前端编辑区每次改动后调用，返回完整的教材 HTML 页面放进 iframe(srcdoc)。"""
    if len(payload.markdown or "") > MAX_MARKDOWN_CHARS:
        raise ApiError("VALIDATION_ERROR", "Markdown 太长了（超过 20 万字符）", 400)
    template = _template_or_400(payload.template)
    html = render_paper(payload.markdown or "", payload.title or "教材预览", template)
    return {"html": html}


@router.post("/export", response_model=ExportOut, status_code=201)
def create_export(payload: ExportReq, db: Session = Depends(get_db)):
    fmt = (payload.format or "html").strip().lower()
    scope = (payload.scope or "textbook").strip().lower()
    template = _template_or_400(payload.template)
    md, title, links = _markdown_for_scope(db, scope, payload.target_id)

    if fmt == "pdf":
        if scope == "textbook":
            print_url = f"/api/textbooks/{payload.target_id}/print"
        elif scope == "tree":
            print_url = f"/api/trees/{payload.target_id}/print"
        else:
            print_url = None
        raise ApiError(
            "EXPORT_FORMAT_UNSUPPORTED",
            "PDF 用浏览器打印：打开打印视图后选择「另存为 PDF」即可",
            501,
            {"print_url": print_url},
        )
    if fmt not in ("html", "md"):
        raise ApiError("VALIDATION_ERROR", "format 只能是 html / md / pdf", 400)

    if payload.title:
        title = payload.title.strip() or title
    now = now_iso()
    row = Export(
        doc_id=links.get("doc_id"),
        tree_id=links.get("tree_id"),
        node_id=links.get("node_id"),
        textbook_id=links.get("textbook_id"),
        template=template,
        format=fmt,
        output_path="",
        created_at=now,
    )
    db.add(row)
    db.flush()  # 拿到 export id，用来命名文件 exports/{id}.{ext}

    rel = f"exports/{row.id}.{fmt}"
    if fmt == "md":
        # Markdown 直接存去掉外层围栏后的原文，方便丢进别的工具继续用
        storage.write_text(rel, md + "\n")
    else:
        # 导出文件里如果含 ```mermaid 代码块，就把 mermaid.min.js 内联进去，双击离线也能画出来
        storage.write_text(rel, render_paper(md, title, template, inline_mermaid=True))
    row.output_path = rel
    db.commit()
    db.refresh(row)

    filename = _safe_filename(title, f"export-{row.id}") + f".{fmt}"
    return {"export_id": row.id, "format": fmt, "url": f"/api/exports/{row.id}/file", "filename": filename}


@router.get("/exports/{export_id}/file")
def download_export(export_id: int, db: Session = Depends(get_db)):
    row = db.get(Export, export_id)
    if row is None or not row.output_path:
        raise ApiError("EXPORT_NOT_FOUND", f"导出记录 {export_id} 不存在", 404)
    path = storage.absolute_path(row.output_path)
    if not path.exists():
        raise ApiError("EXPORT_NOT_FOUND", "导出文件丢失，请重新导出", 404)
    content = path.read_text(encoding="utf-8")
    is_md = row.format == "md"
    ext = ".md" if is_md else ".html"
    media = "text/markdown; charset=utf-8" if is_md else "text/html; charset=utf-8"

    name = f"export-{export_id}{ext}"
    if row.textbook_id:
        tb = db.get(Textbook, row.textbook_id)
        if tb is not None:
            name = _safe_filename(tb.title, f"export-{export_id}") + ext
    ascii_name = name.encode("ascii", "ignore").decode().strip() or f"export-{export_id}{ext}"
    headers = {
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store",
    }
    return Response(content=content, media_type=media, headers=headers)


@router.get("/textbooks/{textbook_id}/print")
def print_view(textbook_id: int, db: Session = Depends(get_db)):
    tb = db.get(Textbook, textbook_id)
    if tb is None:
        raise ApiError("TEXTBOOK_NOT_FOUND", f"教材 {textbook_id} 不存在", 404)
    html = render_print_view(tb.markdown, tb.title, tb.template)
    return Response(content=html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


@router.get("/trees/{tree_id}/print")
def print_tree_view(tree_id: int, db: Session = Depends(get_db)):
    """知识树的打印视图（tree 模板，右上角打印按钮 + autoprint=1 自动弹打印框）。"""
    tree = db.get(KnowledgeTree, tree_id)
    if tree is None:
        raise ApiError("TREE_NOT_FOUND", f"知识树 {tree_id} 不存在", 404)
    html = render_print_view(tree.markdown, tree.title, "tree")
    return Response(content=html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
