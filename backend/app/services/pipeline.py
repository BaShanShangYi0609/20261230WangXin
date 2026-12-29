"""解析流水线：解析 → 建树 → 生成预览，一个会话内完成；失败时把文档标记为 failed。"""
from ..db import get_session_factory
from ..models import Document
from ..utils import title_from_filename
from .parsers import PARSERS
from .parsers.common import ParseContext
from .preview_builder import render_preview
from .storage import absolute_path, write_text
from .tree_builder import build_tree, insert_specs


def parse_and_store_document(doc_id: int) -> None:
    """给 doc_id 跑完整解析流程；调用方负责在线程池里执行（解析是同步阻塞的）。"""
    db = get_session_factory()()
    try:
        doc = db.get(Document, doc_id)
        if doc is None:
            return
        try:
            ctx = ParseContext(db, doc)
            parser = PARSERS[doc.doc_type]
            out = parser(absolute_path(doc.file_path), ctx)

            specs = build_tree(out.blocks, doc.doc_type, title_from_filename(doc.filename))
            insert_specs(db, doc.id, specs)

            html = render_preview(doc.doc_type, out.body_html)
            rel = f"previews/{doc.id}.html"
            write_text(rel, html)

            doc.preview_path = rel
            doc.page_count = out.page_count
            doc.parse_status = "done"
            doc.parse_error = None
            doc.parse_meta = {
                "block_count": out.block_count,
                "warnings": out.warnings + ctx.warnings,
                "blocks": out.blocks,
                "preview_version": "pptx-canvas-v2" if doc.doc_type == "pptx" else "default-v1",
            }
            db.commit()
        except Exception as exc:
            db.rollback()
            doc = db.get(Document, doc_id)
            if doc is not None:
                doc.parse_status = "failed"
                doc.parse_error = str(exc)[:500]
                db.commit()
            raise
    finally:
        db.close()
