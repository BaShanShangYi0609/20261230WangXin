"""图片上传接口 /api/images/upload：给已有文档追加图片节点，或直接新建图片文档。"""
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import Asset, Document, Node
from ..schemas import ImageUploadOut
from ..ser import asset_out, doc_out, node_to_dict
from ..services import storage
from ..services.ocr import recognize
from ..services.parsers.common import ParseContext
from ..services.pipeline import parse_and_store_document
from ..services.preview_builder import append_image_to_preview
from ..services.storage import IMAGE_EXTS, MIME_BY_EXT
from ..services.upload import save_upload
from ..utils import clip, now_iso, title_from_filename

router = APIRouter(prefix="/api/images", tags=["images"])


@router.post("/upload", response_model=ImageUploadOut, status_code=201)
async def upload_image(
    file: UploadFile = File(...),
    doc_id: int | None = Form(None),
    description: str | None = Form(None),
    create_node: bool = Form(True),
    db: Session = Depends(get_db),
):
    original_name = Path((file.filename or "").replace("\\", "/")).name.strip() or "image"
    ext = Path(original_name).suffix.lower()
    if ext not in IMAGE_EXTS:
        raise ApiError("UNSUPPORTED_FILE_TYPE", f"只支持图片：{', '.join(sorted(IMAGE_EXTS))}", 400)
    mime = MIME_BY_EXT.get(ext, "application/octet-stream")

    tmp = storage.new_tmp_path(ext)
    size = await save_upload(file, tmp)

    # ---- 情况 A：不带 doc_id → 新建一个 image 文档，走完整流水线 ----
    if doc_id is None:
        doc = Document(
            filename=original_name,
            doc_type="image",
            file_path="",
            file_size=size,
            parse_status="pending",
            uploaded_at=now_iso(),
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)

        rel = f"uploads/{doc.id}/original{ext}"
        storage.move_into_place(tmp, rel)
        storage.lock_readonly(storage.absolute_path(rel))
        doc.file_path = rel
        db.commit()

        try:
            await run_in_threadpool(parse_and_store_document, doc.id)
        except Exception as exc:
            raise ApiError("PARSE_FAILED", f"图片解析失败：{exc}", 422) from exc

        db.expire_all()
        doc = db.get(Document, doc.id)
        asset = db.execute(select(Asset).where(Asset.doc_id == doc.id).order_by(Asset.id)).scalars().first()
        node = db.execute(select(Node).where(Node.doc_id == doc.id).order_by(Node.id)).scalars().first()
        if asset is None:
            raise ApiError("ASSET_NOT_FOUND", "图片资产创建失败", 500)
        cnt = db.scalar(select(func.count()).select_from(Node).where(Node.doc_id == doc.id)) or 0
        return {
            "doc": doc_out(doc, cnt),
            "asset": asset_out(asset),
            "node": node_to_dict(node) if node is not None else None,
            "ocr_text": asset.ocr_text or "",
            "warnings": (doc.parse_meta or {}).get("warnings", []),
        }

    # ---- 情况 B：带 doc_id → 往已有文档追加一张图 + 可选节点，并写进预览附录 ----
    doc = db.get(Document, doc_id)
    if doc is None:
        tmp.unlink(missing_ok=True)
        raise ApiError("DOC_NOT_FOUND", f"文档 {doc_id} 不存在", 404)

    data = tmp.read_bytes()
    tmp.unlink(missing_ok=True)

    ctx = ParseContext(db, doc)
    asset = ctx.add_asset(data, ext, mime, asset_type="image")
    ocr = recognize(storage.absolute_path(asset.path))
    text = ocr.text
    warns = list(ocr.warnings)
    asset.ocr_text = text or None

    node = None
    if create_node:
        title_src = text or description or original_name
        now = now_iso()
        anchor = {
            "asset_id": asset.id,
            "bbox": [0, 0, 1, 1],
            "quote": clip(text or description or "", 80),
        }
        node = Node(
            doc_id=doc.id,
            parent_id=None,
            title=clip(title_src, 30) or "图片",
            content=(text or description or title_from_filename(original_name))[:4000],
            anchor_type="image_bbox",
            anchor_value=anchor,
            asset_id=asset.id,
            level=0,
            sort_order=(db.scalar(select(func.max(Node.sort_order)).where(Node.doc_id == doc.id, Node.parent_id.is_(None))) or 0) + 1,
            source="manual",  # 手工追加上传的，重建树时不会被删
            created_at=now,
            updated_at=now,
        )
        db.add(node)

    # 预览附录 + parse_meta.blocks 同步追加，保证点节点能在预览里找到这张图
    append_image_to_preview(doc, asset.id, alt=description or "")
    meta = dict(doc.parse_meta or {})
    blocks = list(meta.get("blocks") or [])
    blocks.append(
        {
            "kind": "image",
            "text": text or (description or ""),
            "level": 0,
            "anchor_type": "image_bbox",
            "anchor_value": {"asset_id": asset.id, "bbox": [0, 0, 1, 1], "quote": clip(text or description or "", 80)},
            "asset_id": asset.id,
        }
    )
    meta["blocks"] = blocks
    meta["block_count"] = int(meta.get("block_count") or 0) + 1
    doc.parse_meta = meta

    db.commit()
    db.refresh(asset)
    if node is not None:
        db.refresh(node)

    cnt = db.scalar(select(func.count()).select_from(Node).where(Node.doc_id == doc.id)) or 0
    return {
        "doc": doc_out(doc, cnt),
        "asset": asset_out(asset),
        "node": node_to_dict(node) if node is not None else None,
        "ocr_text": text or "",
        "warnings": warns,
    }
