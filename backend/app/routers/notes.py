"""模块笔记接口 /api/notes。

笔记可以挂在原文、教材、知识树、流程图或时序图上，每条记录同时保存它属于该模块的哪个部分
（section_key / section_title）。原文笔记仍会由 preview.html 动态注入；其它模块由对应面板
在自己的内容区域就地展示，按部分收起 / 展开。
"""
from fastapi import APIRouter, Depends, Response
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import Diagram, Document, KnowledgeTree, Node, Note, Textbook
from ..schemas import NoteCreate, NoteList, NoteOut, NoteUpdate
from ..ser import note_out
from ..utils import now_iso

router = APIRouter(prefix="/api/notes", tags=["notes"])

MAX_QUOTE = 1000
MAX_CONTENT = 4000
MAX_SECTION_KEY = 160
MAX_SECTION_TITLE = 220
TARGET_TYPES = ("document", "textbook", "tree", "diagram")


def _get_or_404(db: Session, note_id: int) -> Note:
    row = db.get(Note, note_id)
    if row is None:
        raise ApiError("NOTE_NOT_FOUND", f"笔记 {note_id} 不存在", 404)
    return row


def _normalize_target(db: Session, doc_id: int, target_type: str | None, target_id: int | None) -> tuple[str, int]:
    """校验笔记归属的模块，返回规范化的 (target_type, target_id)。"""
    tt = (target_type or "document").strip().lower()
    if tt not in TARGET_TYPES:
        raise ApiError("VALIDATION_ERROR", f"target_type 只能是 {' / '.join(TARGET_TYPES)}", 400)
    if tt == "document":
        return tt, doc_id
    if target_id is None:
        raise ApiError("VALIDATION_ERROR", f"target_type={tt} 时必须传 target_id", 400)

    if tt == "textbook":
        row = db.get(Textbook, target_id)
        owner = row.doc_id if row is not None else None
    elif tt == "tree":
        row = db.get(KnowledgeTree, target_id)
        owner = row.doc_id if row is not None else None
    else:
        row = db.get(Diagram, target_id)
        owner = None
        if row is not None:
            if row.node_id is not None:
                node = db.get(Node, row.node_id)
                owner = node.doc_id if node is not None else None
            elif row.textbook_id is not None:
                tb = db.get(Textbook, row.textbook_id)
                owner = tb.doc_id if tb is not None else None
    if row is None:
        raise ApiError("NOTE_TARGET_NOT_FOUND", f"笔记所属目标（{tt} #{target_id}）不存在", 404)
    if owner is not None and owner != doc_id:
        raise ApiError("VALIDATION_ERROR", "笔记所属目标不属于当前资料", 400)
    return tt, target_id


@router.get("", response_model=NoteList)
def list_notes(
    doc_id: int | None = None,
    target_type: str | None = None,
    target_id: int | None = None,
    db: Session = Depends(get_db),
):
    q = select(Note)
    if doc_id is not None:
        q = q.where(Note.doc_id == doc_id)
    if target_type is not None:
        tt = target_type.strip().lower()
        if tt not in TARGET_TYPES:
            raise ApiError("VALIDATION_ERROR", f"target_type 只能是 {' / '.join(TARGET_TYPES)}", 400)
        q = q.where(Note.target_type == tt)
        if target_id is not None:
            if tt == "document":
                # 兼容升级前还没写 target_id 的原文笔记。
                q = q.where(
                    or_(
                        Note.target_id == target_id,
                        and_(Note.target_id.is_(None), Note.doc_id == target_id),
                    )
                )
            else:
                q = q.where(Note.target_id == target_id)
    elif target_id is not None:
        q = q.where(Note.target_id == target_id)
    rows = db.execute(q.order_by(Note.id.asc()).limit(1000)).scalars().all()
    return {"items": [note_out(n) for n in rows]}


@router.post("", response_model=NoteOut, status_code=201)
def create_note(payload: NoteCreate, db: Session = Depends(get_db)):
    if db.get(Document, payload.doc_id) is None:
        raise ApiError("DOC_NOT_FOUND", f"文档 {payload.doc_id} 不存在", 404)
    content = (payload.content or "").strip()
    if not content:
        raise ApiError("VALIDATION_ERROR", "笔记内容不能为空", 400)
    if len(content) > MAX_CONTENT:
        raise ApiError("VALIDATION_ERROR", f"笔记太长了（最多 {MAX_CONTENT} 字）", 400)
    quote = (payload.quote or "").strip()[:MAX_QUOTE]
    section_key = (payload.section_key or "").strip()[:MAX_SECTION_KEY]
    section_title = (payload.section_title or "").strip()[:MAX_SECTION_TITLE]
    target_type, target_id = _normalize_target(db, payload.doc_id, payload.target_type, payload.target_id)
    source = "ai" if (payload.source or "").strip().lower() == "ai" else "manual"
    row = Note(
        doc_id=payload.doc_id,
        quote=quote,
        content=content,
        source=source,
        target_type=target_type,
        target_id=target_id,
        section_key=section_key,
        section_title=section_title,
        created_at=now_iso(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return note_out(row)


@router.put("/{note_id}", response_model=NoteOut)
def update_note(note_id: int, payload: NoteUpdate, db: Session = Depends(get_db)):
    row = _get_or_404(db, note_id)
    fields = payload.model_fields_set
    if "content" in fields:
        content = (payload.content or "").strip()
        if not content:
            raise ApiError("VALIDATION_ERROR", "笔记内容不能为空", 400)
        row.content = content[:MAX_CONTENT]
    if "quote" in fields:
        row.quote = (payload.quote or "").strip()[:MAX_QUOTE]
    if "section_key" in fields:
        row.section_key = (payload.section_key or "").strip()[:MAX_SECTION_KEY]
    if "section_title" in fields:
        row.section_title = (payload.section_title or "").strip()[:MAX_SECTION_TITLE]
    db.commit()
    db.refresh(row)
    return note_out(row)


@router.delete("/{note_id}", status_code=204)
def delete_note(note_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, note_id)
    db.delete(row)
    db.commit()
    return Response(status_code=204)
