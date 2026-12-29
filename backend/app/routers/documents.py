"""文档相关接口：上传、列表、详情、树、预览、重建树、删除。"""
import json
import logging
import re
from collections import deque
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import Diagram, Document, Export, GenerationLog, KnowledgeTree, Node, Note, Textbook
from ..schemas import DocList, DocumentOut, TreeOut
from ..ser import build_tree_map, doc_out, doc_tree_rows
from ..services import storage
from ..services.cleanup import remove_files_best_effort
from ..services.note_render import inject_notes_into_html
from ..services.pipeline import parse_and_store_document
from ..services.storage import (
    CODE_MAX_FILES,
    CODE_MAX_FILE_BYTES,
    CODE_MAX_TOTAL_BYTES,
    EXT_TO_DOC_TYPE,
    is_code_path,
)
from ..services.tree_builder import build_tree, insert_specs
from ..services.upload import save_upload
from ..utils import now_iso, title_from_filename

router = APIRouter(prefix="/api/documents", tags=["documents"])
logger = logging.getLogger(__name__)


def get_doc_or_404(db: Session, doc_id: int) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise ApiError("DOC_NOT_FOUND", f"文档 {doc_id} 不存在", 404)
    return doc


def node_count(db: Session, doc_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Node).where(Node.doc_id == doc_id)) or 0


def _cleanup_doc(db: Session, doc: Document) -> None:
    """删除文档及其派生记录；数据库提交成功后才删除磁盘文件。"""
    doc_id = doc.id
    try:
        row = db.get(Document, doc_id)
        if row is None:
            return
        node_ids = list(db.scalars(select(Node.id).where(Node.doc_id == doc_id)))
        tree_ids = list(db.scalars(select(KnowledgeTree.id).where(KnowledgeTree.doc_id == doc_id)))
        textbook_ids = list(db.scalars(select(Textbook.id).where(Textbook.doc_id == doc_id)))
        export_filters = [Export.doc_id == doc_id]
        if node_ids:
            export_filters.append(Export.node_id.in_(node_ids))
        if tree_ids:
            export_filters.append(Export.tree_id.in_(tree_ids))
        if textbook_ids:
            export_filters.append(Export.textbook_id.in_(textbook_ids))
        export_rows = list(db.scalars(select(Export).where(or_(*export_filters))))
        export_paths = [row.output_path for row in export_rows if row.output_path]
        for export_row in export_rows:
            db.delete(export_row)
        for tree in db.scalars(select(KnowledgeTree).where(KnowledgeTree.doc_id == doc_id)):
            db.delete(tree)
        for log in db.scalars(select(GenerationLog).where(GenerationLog.doc_id == doc_id)):
            db.delete(log)
        for diagram in db.scalars(select(Diagram).where(Diagram.doc_id == doc_id)):
            db.delete(diagram)
        db.flush()
        db.delete(row)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("删除文档 %s 的数据库记录失败，保留磁盘文件", doc_id)
        raise
    # 数据库记录已经确实删除，再清理文件；文件清理失败不应把已成功的删除变成 500。
    remove_files_best_effort(
        [f"uploads/{doc_id}", f"assets/{doc_id}", f"previews/{doc_id}.html", *export_paths],
        reason=f"文档 {doc_id} 已删除",
    )


@router.post("/upload", response_model=DocumentOut, status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    auto_parse: bool = True,
    db: Session = Depends(get_db),
):
    original_name = Path((file.filename or "").replace("\\", "/")).name.strip() or "未命名文件"
    ext = Path(original_name).suffix.lower()
    doc_type = EXT_TO_DOC_TYPE.get(ext)
    if doc_type is None and is_code_path(original_name):
        doc_type = "code"
    if doc_type is None:
        raise ApiError(
            "UNSUPPORTED_FILE_TYPE",
            f"不支持的文件类型：{ext or '（无扩展名）'}；允许：{', '.join(sorted(EXT_TO_DOC_TYPE))} 或常见代码文件（.c/.cpp/.ino/.py/.js/.ts 等）",
            400,
        )

    tmp = storage.new_tmp_path(ext)
    size = await save_upload(file, tmp)

    doc = Document(
        filename=original_name,
        doc_type=doc_type,
        file_path="",
        file_size=size,
        parse_status="pending",
        uploaded_at=now_iso(),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    # 原文件落盘：普通文档存 uploads/{id}/original.<ext>；代码文件按项目文件夹存 uploads/{id}/project/<文件名>
    try:
        if doc_type == "code":
            rel_dir = f"uploads/{doc.id}/project"
            storage.move_into_place(tmp, f"{rel_dir}/{original_name}")
            storage.lock_readonly(storage.absolute_path(f"{rel_dir}/{original_name}"))
            doc.file_path = rel_dir
        else:
            rel = f"uploads/{doc.id}/original{ext}"
            storage.move_into_place(tmp, rel)
            storage.lock_readonly(storage.absolute_path(rel))
            doc.file_path = rel
        db.commit()
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        _cleanup_doc(db, doc)
        raise ApiError("INTERNAL_ERROR", f"保存文件失败：{exc}", 500) from exc

    if auto_parse:
        try:
            await run_in_threadpool(parse_and_store_document, doc.id)
        except Exception as exc:
            _cleanup_doc(db, doc)
            raise ApiError("PARSE_FAILED", f"文件解析失败：{exc}", 422) from exc

    db.expire_all()
    doc = get_doc_or_404(db, doc.id)
    return doc_out(doc, node_count(db, doc.id))


def _safe_rel_path(raw: str) -> str | None:
    """规范化浏览器传来的相对路径：统一斜杠、去空段和 ..、替换 Windows 非法字符。"""
    parts = []
    for seg in (raw or "").replace("\\", "/").split("/"):
        seg = seg.strip()
        if not seg or seg in (".", ".."):
            continue
        seg = re.sub(r'[<>:"|?*\x00-\x1f]', "_", seg)
        parts.append(seg)
    if not parts:
        return None
    return "/".join(parts)


@router.post("/upload-folder", response_model=DocumentOut, status_code=201)
async def upload_folder(
    files: list[UploadFile] = File(...),
    paths: str = Form("[]"),
    folder_name: str = Form(""),
    auto_parse: bool = True,
    db: Session = Depends(get_db),
):
    """上传一个本地文件夹（保留相对目录结构），只保存常见代码 / 文本文件。"""
    try:
        raw_paths = json.loads(paths or "[]")
    except Exception:
        raise ApiError("VALIDATION_ERROR", "paths 需要是 JSON 字符串数组", 400)
    if not isinstance(raw_paths, list) or len(raw_paths) != len(files):
        raise ApiError("VALIDATION_ERROR", "paths 的数量必须和上传的文件数量一致", 400)
    if len(files) > CODE_MAX_FILES + 200:
        raise ApiError("VALIDATION_ERROR", f"文件夹里文件太多（一次最多 {CODE_MAX_FILES} 个可查看文件），请挑主要代码文件夹上传", 400)

    norm_paths: list[str | None] = [_safe_rel_path(str(p)) for p in raw_paths]
    root_name = (folder_name or "").strip()
    if not root_name:
        first = next((p for p in norm_paths if p), None)
        if first and "/" in first:
            root_name = first.split("/", 1)[0]

    # 浏览器选择文件夹时路径都带一层根文件夹名，这里去掉它（根名单独作为项目标题）
    valid = [p for p in norm_paths if p]
    if root_name and valid and all(p.startswith(root_name + "/") for p in valid):
        norm_paths = [p[len(root_name) + 1 :] if p and p.startswith(root_name + "/") else None for p in norm_paths]

    keep: list[tuple[UploadFile, str]] = []
    seen: set[str] = set()
    for up, rel in zip(files, norm_paths):
        if not rel or rel in seen:
            continue
        if not is_code_path(rel):
            continue
        seen.add(rel)
        keep.append((up, rel))
        if len(keep) >= CODE_MAX_FILES:
            break

    if not keep:
        raise ApiError(
            "UNSUPPORTED_FILE_TYPE",
            "文件夹里没有找到可查看的代码或文本文件（支持 .c/.cpp/.h/.ino/.py/.js/.ts/.java 等常见源码，自动跳过 node_modules、.git、构建产物）",
            400,
        )

    doc = Document(
        filename=root_name or "代码项目",
        doc_type="code",
        file_path="",
        file_size=0,
        parse_status="pending",
        uploaded_at=now_iso(),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    doc_id = doc.id
    rel_dir = f"uploads/{doc_id}/project"

    try:
        total_bytes = 0
        saved = 0
        for up, rel in keep:
            data = await up.read()
            if not data:
                continue
            if len(data) > CODE_MAX_FILE_BYTES:
                raise ApiError("VALIDATION_ERROR", f"文件太大：{rel}（单个文件不能超过 {CODE_MAX_FILE_BYTES // 1024} KB）", 400)
            if b"\x00" in data[:4096]:
                continue  # 疑似二进制，跳过
            total_bytes += len(data)
            if total_bytes > CODE_MAX_TOTAL_BYTES:
                raise ApiError("VALIDATION_ERROR", f"整个文件夹超过 {CODE_MAX_TOTAL_BYTES // (1024 * 1024)} MB，请删掉无关文件再上传", 400)
            storage.write_bytes(f"{rel_dir}/{rel}", data)
            saved += 1
        if saved == 0:
            raise ApiError("VALIDATION_ERROR", "没有读取到可查看的代码或文本文件内容", 400)
        doc.file_size = total_bytes
        doc.file_path = rel_dir
        db.commit()
    except ApiError:
        db.rollback()
        row = db.get(Document, doc_id)
        if row is not None:
            _cleanup_doc(db, row)
        raise
    except Exception as exc:
        db.rollback()
        row = db.get(Document, doc_id)
        if row is not None:
            _cleanup_doc(db, row)
        raise ApiError("INTERNAL_ERROR", f"保存文件夹失败：{exc}", 500) from exc

    if auto_parse:
        try:
            await run_in_threadpool(parse_and_store_document, doc_id)
        except Exception as exc:
            row = db.get(Document, doc_id)
            if row is not None:
                _cleanup_doc(db, row)
            raise ApiError("PARSE_FAILED", f"代码项目解析失败：{exc}", 422) from exc

    db.expire_all()
    doc = get_doc_or_404(db, doc_id)
    return doc_out(doc, node_count(db, doc_id))


@router.get("", response_model=DocList)
def list_documents(limit: int = 50, offset: int = 0, db: Session = Depends(get_db)):
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    rows = list(
        db.execute(
            select(Document)
            .order_by(Document.uploaded_at.desc(), Document.id.desc())
            .offset(offset)
            .limit(limit)
        )
        .scalars()
        .all()
    )
    ids = [d.id for d in rows]
    counts: dict[int, int] = {}
    if ids:
        counts = dict(
            db.execute(
                select(Node.doc_id, func.count(Node.id)).where(Node.doc_id.in_(ids)).group_by(Node.doc_id)
            ).all()
        )
    total = db.scalar(select(func.count()).select_from(Document)) or 0
    return {"items": [doc_out(d, counts.get(d.id, 0)) for d in rows], "total": total}


@router.get("/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: int, db: Session = Depends(get_db)):
    doc = get_doc_or_404(db, doc_id)
    return doc_out(doc, node_count(db, doc.id))


@router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    doc = get_doc_or_404(db, doc_id)
    _cleanup_doc(db, doc)
    return Response(status_code=204)


@router.get("/{doc_id}/tree", response_model=TreeOut)
def get_tree(doc_id: int, db: Session = Depends(get_db)):
    get_doc_or_404(db, doc_id)
    roots, _ = build_tree_map(doc_tree_rows(db, doc_id))
    return {"doc_id": doc_id, "nodes": roots}


@router.post("/{doc_id}/tree/rebuild", response_model=TreeOut)
def rebuild_tree(doc_id: int, db: Session = Depends(get_db)):
    """按 parse_meta 里存的 blocks 重新规则建树。

    手工节点及其子树、节点上的流程图、教材的来源节点关联都会保留：
    原本挂在规则节点下的手工节点提升到根级；规则节点重建后，
    图中的文字/教材记录通过锚点映射到对应的新规则节点。
    """
    doc = get_doc_or_404(db, doc_id)
    blocks = list((doc.parse_meta or {}).get("blocks") or [])
    old_nodes = list(db.scalars(select(Node).where(Node.doc_id == doc_id)))
    old_rule_nodes = sorted((n for n in old_nodes if n.source != "manual"), key=lambda n: n.id)
    rule_ids = [n.id for n in old_rule_nodes]
    rule_id_set = set(rule_ids)
    detached_manual = sorted(
        (n for n in old_nodes if n.source == "manual" and n.parent_id in rule_id_set),
        key=lambda n: n.id,
    )

    def node_key(node: Node) -> str:
        # 锚点对应解析出的原文块，重建前后不变；不把可被手工改过的 title 放进 key。
        return json.dumps(
            [node.anchor_type, node.anchor_value or {}],
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )

    # 先记下指向规则节点的引用，并临时断开，避免 DELETE 的级联把它们一起删掉。
    diagram_links: list[tuple[int, int]] = []
    textbook_links: list[tuple[int, int]] = []
    if rule_ids:
        diagram_links = [
            (d.id, d.node_id)
            for d in db.scalars(select(Diagram).where(Diagram.node_id.in_(rule_ids)))
            if d.node_id is not None
        ]
        textbook_links = [
            (tb.id, tb.source_node_id)
            for tb in db.scalars(select(Textbook).where(Textbook.source_node_id.in_(rule_ids)))
            if tb.source_node_id is not None
        ]
        db.execute(update(Diagram).where(Diagram.node_id.in_(rule_ids)).values(node_id=None))
        db.execute(update(Textbook).where(Textbook.source_node_id.in_(rule_ids)).values(source_node_id=None))
        db.execute(
            update(Node).where(Node.parent_id.in_(rule_ids), Node.source == "manual").values(parent_id=None)
        )
        db.flush()
        db.execute(
            delete(Node).where(Node.doc_id == doc_id, Node.source != "manual"),
            execution_options={"synchronize_session": False},
        )
        db.flush()

    specs = build_tree(blocks, doc.doc_type, title_from_filename(doc.filename))
    new_rule_nodes = insert_specs(db, doc_id, specs, source="rule")

    # 按锚点出现顺序把旧规则节点映射到新规则节点（同一锚点的父/子链也保持原顺序）。
    old_by_key: dict[str, deque[int]] = {}
    for node in old_rule_nodes:
        old_by_key.setdefault(node_key(node), deque()).append(node.id)
    old_to_new: dict[int, int] = {}
    for node in sorted(new_rule_nodes, key=lambda n: n.id):
        queue = old_by_key.get(node_key(node))
        if queue:
            old_to_new[queue.popleft()] = node.id

    for diagram_id, old_node_id in diagram_links:
        db.execute(
            update(Diagram).where(Diagram.id == diagram_id).values(node_id=old_to_new.get(old_node_id))
        )
    for textbook_id, old_node_id in textbook_links:
        db.execute(
            update(Textbook)
            .where(Textbook.id == textbook_id)
            .values(source_node_id=old_to_new.get(old_node_id))
        )

    # 被提升到根级的手工节点排在新规则根之后，并刷新它和子树的 level。
    if detached_manual:
        next_sort = max((n.sort_order for n in new_rule_nodes if n.parent_id is None), default=0) + 1
        for root in detached_manual:
            root.sort_order = next_sort
            next_sort += 1
            frontier: list[tuple[int, int]] = [(root.id, 0)]
            while frontier:
                node_id, level = frontier.pop()
                db.execute(update(Node).where(Node.id == node_id).values(level=level))
                kids = list(db.scalars(select(Node.id).where(Node.parent_id == node_id)))
                frontier.extend((kid_id, level + 1) for kid_id in kids)

    db.commit()
    db.expire_all()
    roots, _ = build_tree_map(doc_tree_rows(db, doc_id))
    return {"doc_id": doc_id, "nodes": roots}


@router.get("/{doc_id}/preview")
def preview_meta(doc_id: int, db: Session = Depends(get_db)):
    doc = get_doc_or_404(db, doc_id)
    meta = doc.parse_meta or {}
    return {
        "doc_id": doc.id,
        "doc_type": doc.doc_type,
        "preview_url": f"/api/documents/{doc.id}/preview.html" if doc.preview_path else None,
        "page_count": doc.page_count,
        "block_count": meta.get("block_count", 0),
        "warnings": meta.get("warnings", []),
    }


@router.get("/{doc_id}/preview.html")
def preview_html(doc_id: int, db: Session = Depends(get_db)):
    doc = get_doc_or_404(db, doc_id)
    if not doc.preview_path:
        raise ApiError("PREVIEW_NOT_FOUND", "该文档还没有预览（解析未完成）", 404)
    path = storage.absolute_path(doc.preview_path)
    if not path.exists():
        raise ApiError("PREVIEW_NOT_FOUND", "预览文件丢失，可重新上传", 404)
    html = path.read_text(encoding="utf-8")
    # 把这份文档的原文笔记动态注入到预览里（浅红小字楷体，不改磁盘上的预览文件）
    notes = db.execute(
        select(Note)
        .where(Note.doc_id == doc_id, Note.target_type == "document")
        .order_by(Note.id.asc())
    ).scalars().all()
    if notes:
        html = inject_notes_into_html(html, notes)
    return Response(content=html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
