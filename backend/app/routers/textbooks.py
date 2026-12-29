"""教材（textbooks）CRUD：生成结果和人工编辑都落在这张表上。"""
from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import Document, Export, Node, Note, Textbook
from ..schemas import TextbookCreate, TextbookList, TextbookOut, TextbookUpdate
from ..ser import textbook_out
from ..services.exporter import TEMPLATES
from ..services.cleanup import remove_files_best_effort
from ..utils import now_iso

router = APIRouter(prefix="/api/textbooks", tags=["textbooks"])


def get_textbook_or_404(db: Session, textbook_id: int) -> Textbook:
    tb = db.get(Textbook, textbook_id)
    if tb is None:
        raise ApiError("TEXTBOOK_NOT_FOUND", f"教材 {textbook_id} 不存在", 404)
    return tb


@router.get("", response_model=TextbookList)
def list_textbooks(doc_id: int | None = None, db: Session = Depends(get_db)):
    q = select(Textbook).order_by(Textbook.updated_at.desc(), Textbook.id.desc())
    if doc_id is not None:
        q = q.where(Textbook.doc_id == doc_id)
    rows = db.execute(q.limit(100)).scalars().all()
    return {"items": [textbook_out(t) for t in rows]}


@router.post("", response_model=TextbookOut, status_code=201)
def create_textbook(payload: TextbookCreate, db: Session = Depends(get_db)):
    title = (payload.title or "").strip()
    if not title:
        raise ApiError("VALIDATION_ERROR", "title 不能为空", 400)
    template = payload.template if payload.template in TEMPLATES else None
    if template is None:
        raise ApiError("VALIDATION_ERROR", f"template 只能是 {' / '.join(TEMPLATES)}", 400)
    if payload.doc_id is not None:
        if db.get(Document, payload.doc_id) is None:
            raise ApiError("DOC_NOT_FOUND", f"文档 {payload.doc_id} 不存在", 404)
    if payload.source_node_id is not None:
        node = db.get(Node, payload.source_node_id)
        if node is None:
            raise ApiError("NODE_NOT_FOUND", f"节点 {payload.source_node_id} 不存在", 404)

    now = now_iso()
    tb = Textbook(
        doc_id=payload.doc_id,
        source_node_id=payload.source_node_id,
        title=title[:120],
        template=template,
        markdown=payload.markdown or "",
        created_at=now,
        updated_at=now,
    )
    db.add(tb)
    db.commit()
    db.refresh(tb)
    return textbook_out(tb)


@router.get("/{textbook_id}", response_model=TextbookOut)
def get_textbook(textbook_id: int, db: Session = Depends(get_db)):
    return textbook_out(get_textbook_or_404(db, textbook_id))


@router.put("/{textbook_id}", response_model=TextbookOut)
def update_textbook(textbook_id: int, payload: TextbookUpdate, db: Session = Depends(get_db)):
    tb = get_textbook_or_404(db, textbook_id)
    fields = payload.model_fields_set
    if "title" in fields:
        title = (payload.title or "").strip()
        if not title:
            raise ApiError("VALIDATION_ERROR", "title 不能为空", 400)
        tb.title = title[:120]
    if "markdown" in fields:
        tb.markdown = payload.markdown or ""
    if "template" in fields:
        if payload.template not in TEMPLATES:
            raise ApiError("VALIDATION_ERROR", f"template 只能是 {' / '.join(TEMPLATES)}", 400)
        tb.template = payload.template or "biology"
    tb.updated_at = now_iso()
    db.commit()
    db.refresh(tb)
    return textbook_out(tb)


@router.delete("/{textbook_id}", status_code=204)
def delete_textbook(textbook_id: int, db: Session = Depends(get_db)):
    tb = get_textbook_or_404(db, textbook_id)
    export_rows = list(db.scalars(select(Export).where(Export.textbook_id == textbook_id)))
    export_paths = [e.output_path for e in export_rows if e.output_path]
    for export_row in export_rows:
        db.delete(export_row)
    for note in db.scalars(select(Note).where(Note.target_type == "textbook", Note.target_id == textbook_id)):
        db.delete(note)
    db.delete(tb)
    db.commit()
    remove_files_best_effort(export_paths, reason=f"教材 {textbook_id} 已删除")
    return Response(status_code=204)
