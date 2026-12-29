"""流程图（Mermaid）记录的增删改查 /api/diagrams。

生成走 /api/generate/mermaid；这里只管已保存结果的读取、人工改源码保存、删除。
"""
from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import Diagram, Document, Node, Note, Textbook
from ..schemas import DiagramCreate, DiagramList, DiagramOut, DiagramReorderReq, DiagramUpdate
from ..ser import diagram_out
from ..services import mermaid_util
from ..utils import now_iso

router = APIRouter(prefix="/api/diagrams", tags=["diagrams"])

VALID_TYPES = ("auto", "flowchart", "sequence")


def _get_or_404(db: Session, diagram_id: int) -> Diagram:
    d = db.get(Diagram, diagram_id)
    if d is None:
        raise ApiError("DIAGRAM_NOT_FOUND", f"流程图 {diagram_id} 不存在", 404)
    return d


def _diagram_label(diagram_type: str) -> str:
    return "时序图" if diagram_type == "sequence" else "流程图"


def _next_name(db: Session, doc_id: int | None, diagram_type: str) -> str:
    label = _diagram_label(diagram_type)
    count = 0
    if doc_id is not None:
        count = db.scalar(select(func.count()).select_from(Diagram).where(Diagram.doc_id == doc_id, Diagram.diagram_type == diagram_type)) or 0
    return f"{label} {count + 1}"


@router.get("", response_model=DiagramList)
def list_diagrams(
    node_id: int | None = None, textbook_id: int | None = None, doc_id: int | None = None, db: Session = Depends(get_db)
):
    q = select(Diagram).order_by(Diagram.sort_order.asc(), Diagram.id.asc()).limit(1000)
    if node_id is not None:
        q = q.where(Diagram.node_id == node_id)
    if textbook_id is not None:
        q = q.where(Diagram.textbook_id == textbook_id)
    if doc_id is not None:
        q = q.where(Diagram.doc_id == doc_id)
    rows = db.execute(q).scalars().all()
    return {"items": [diagram_out(d) for d in rows]}


@router.post("", response_model=DiagramOut, status_code=201)
def create_diagram(payload: DiagramCreate, db: Session = Depends(get_db)):
    dtype = (payload.diagram_type or "auto").strip().lower()
    if dtype not in VALID_TYPES:
        raise ApiError("VALIDATION_ERROR", "diagram_type 只能是 auto / flowchart / sequence", 400)
    source = (payload.mermaid_source or "").strip()
    if not source:
        raise ApiError("VALIDATION_ERROR", "mermaid_source 不能为空", 400)
    owner_doc = payload.doc_id
    if payload.node_id is not None:
        node = db.get(Node, payload.node_id)
        if node is None:
            raise ApiError("NODE_NOT_FOUND", f"节点 {payload.node_id} 不存在", 404)
        if owner_doc is not None and node.doc_id != owner_doc:
            raise ApiError("VALIDATION_ERROR", "节点不属于当前资料", 400)
        owner_doc = node.doc_id
    if payload.textbook_id is not None:
        tb = db.get(Textbook, payload.textbook_id)
        if tb is None:
            raise ApiError("TEXTBOOK_NOT_FOUND", f"教材 {payload.textbook_id} 不存在", 404)
        if owner_doc is not None and tb.doc_id is not None and tb.doc_id != owner_doc:
            raise ApiError("VALIDATION_ERROR", "教材不属于当前资料", 400)
        owner_doc = tb.doc_id or owner_doc
    if owner_doc is not None and db.get(Document, owner_doc) is None:
        raise ApiError("DOC_NOT_FOUND", f"文档 {owner_doc} 不存在", 404)

    now = now_iso()
    resolved_type = dtype if dtype != "auto" else mermaid_util.infer_diagram_type(source)
    max_sort = 0
    if owner_doc is not None:
        max_sort = db.scalar(
            select(func.max(Diagram.sort_order)).where(
                Diagram.doc_id == owner_doc, Diagram.diagram_type == resolved_type
            )
        ) or 0
    row = Diagram(
        doc_id=owner_doc,
        name=(payload.name or "").strip()[:120] or _next_name(db, owner_doc, resolved_type),
        sort_order=max_sort + 1,
        node_id=payload.node_id,
        textbook_id=payload.textbook_id,
        diagram_type=resolved_type,
        mermaid_source=source[:20000],
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return diagram_out(row)


@router.post("/reorder", response_model=DiagramList)
def reorder_diagrams(payload: DiagramReorderReq, db: Session = Depends(get_db)):
    """保存右侧图层栏的顺序：ids 必须恰好是该资料、该类型的全部图，按从前到后排列。"""
    dtype = (payload.diagram_type or "").strip().lower()
    if dtype not in ("flowchart", "sequence"):
        raise ApiError("VALIDATION_ERROR", "diagram_type 只能是 flowchart / sequence", 400)
    ids = list(payload.ids)
    if not ids or len(set(ids)) != len(ids):
        raise ApiError("VALIDATION_ERROR", "ids 不能为空或重复", 400)
    existing = list(
        db.scalars(select(Diagram).where(Diagram.doc_id == payload.doc_id, Diagram.diagram_type == dtype))
    )
    if len(existing) != len(ids) or {d.id for d in existing} != set(ids):
        raise ApiError("VALIDATION_ERROR", "排序列表必须包含该资料下这一类型的全部图", 400)
    by_id = {d.id: d for d in existing}
    for index, diagram_id in enumerate(ids, start=1):
        by_id[diagram_id].sort_order = index
        by_id[diagram_id].updated_at = now_iso()
    db.commit()
    return {"items": [diagram_out(by_id[i]) for i in ids]}


@router.get("/{diagram_id}", response_model=DiagramOut)
def get_diagram(diagram_id: int, db: Session = Depends(get_db)):
    return diagram_out(_get_or_404(db, diagram_id))


@router.put("/{diagram_id}", response_model=DiagramOut)
def update_diagram(diagram_id: int, payload: DiagramUpdate, db: Session = Depends(get_db)):
    row = _get_or_404(db, diagram_id)
    fields = payload.model_fields_set
    if "name" in fields:
        name = (payload.name or "").strip()[:120]
        row.name = name or _next_name(db, row.doc_id, row.diagram_type)
    if "mermaid_source" in fields:
        source = (payload.mermaid_source or "").strip()
        if not source:
            raise ApiError("VALIDATION_ERROR", "mermaid_source 不能为空", 400)
        row.mermaid_source = source[:20000]
        # 改了源码但没显式给 diagram_type 时，按新源码首行重新推断类型（flowchart ↔ sequence）
        if "diagram_type" not in fields or payload.diagram_type is None:
            row.diagram_type = mermaid_util.infer_diagram_type(row.mermaid_source)
    if "diagram_type" in fields and payload.diagram_type is not None:
        dtype = payload.diagram_type.strip().lower()
        if dtype not in VALID_TYPES:
            raise ApiError("VALIDATION_ERROR", "diagram_type 只能是 auto / flowchart / sequence", 400)
        row.diagram_type = dtype if dtype != "auto" else mermaid_util.infer_diagram_type(row.mermaid_source)
    row.updated_at = now_iso()
    db.commit()
    db.refresh(row)
    return diagram_out(row)


@router.delete("/{diagram_id}", status_code=204)
def delete_diagram(diagram_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, diagram_id)
    for note in db.scalars(select(Note).where(Note.target_type == "diagram", Note.target_id == diagram_id)):
        db.delete(note)
    db.delete(row)
    db.commit()
    return Response(status_code=204)
