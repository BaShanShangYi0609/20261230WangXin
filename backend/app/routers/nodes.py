"""知识树节点接口：改标题/内容/父节点、手工新增、删除。"""
from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import Document, Node
from ..schemas import NodeCreate, NodeUpdate, TreeNode
from ..ser import node_subtree
from ..services.anchors import ANCHOR_TYPES
from ..utils import now_iso

router = APIRouter(prefix="/api/nodes", tags=["nodes"])


def _get_node_or_404(db: Session, node_id: int) -> Node:
    node = db.get(Node, node_id)
    if node is None:
        raise ApiError("NODE_NOT_FOUND", f"节点 {node_id} 不存在", 404)
    return node


def _recompute_levels(db: Session, node: Node) -> None:
    """node.level 已经算好，这里把它的子孙 level 逐层往下刷新。"""
    frontier = [(node.id, node.level)]
    while frontier:
        pid, plevel = frontier.pop()
        kids = db.execute(select(Node).where(Node.parent_id == pid)).scalars().all()
        for k in kids:
            k.level = plevel + 1
            frontier.append((k.id, k.level))


def _next_sort(db: Session, doc_id: int, parent_id: int | None) -> int:
    if parent_id is None:
        cond = Node.doc_id == doc_id, Node.parent_id.is_(None)
    else:
        cond = (Node.parent_id == parent_id,)
    cur = db.scalar(select(func.max(Node.sort_order)).where(*cond)) or 0
    return cur + 1


@router.post("", response_model=TreeNode, status_code=201)
def create_node(payload: NodeCreate, db: Session = Depends(get_db)):
    doc = db.get(Document, payload.doc_id)
    if doc is None:
        raise ApiError("DOC_NOT_FOUND", f"文档 {payload.doc_id} 不存在", 404)

    parent = None
    if payload.parent_id is not None:
        parent = db.get(Node, payload.parent_id)
        if parent is None or parent.doc_id != doc.id:
            raise ApiError("PARENT_NOT_FOUND", "父节点不存在，或不属于该文档", 404)

    title = (payload.title or "").strip()
    if not title:
        raise ApiError("VALIDATION_ERROR", "title 不能为空", 400)
    anchor_type = payload.anchor_type or "virtual"
    if anchor_type not in ANCHOR_TYPES:
        raise ApiError("VALIDATION_ERROR", f"anchor_type 只能是 {', '.join(ANCHOR_TYPES)}", 400)

    now = now_iso()
    node = Node(
        doc_id=doc.id,
        parent_id=parent.id if parent is not None else None,
        title=title[:200],
        content=payload.content,
        anchor_type=anchor_type,
        anchor_value=payload.anchor_value or {},
        asset_id=payload.asset_id,
        level=(parent.level + 1) if parent is not None else 0,
        sort_order=_next_sort(db, doc.id, parent.id if parent is not None else None),
        source="manual",
        created_at=now,
        updated_at=now,
    )
    db.add(node)
    db.commit()
    db.refresh(node)
    return node_subtree(db, node)


@router.put("/{node_id}", response_model=TreeNode)
def update_node(node_id: int, payload: NodeUpdate, db: Session = Depends(get_db)):
    node = _get_node_or_404(db, node_id)
    fields = payload.model_fields_set  # 只处理请求里真的带了的字段

    if "title" in fields:
        title = (payload.title or "").strip()
        if not title:
            raise ApiError("VALIDATION_ERROR", "title 不能为空", 400)
        node.title = title[:200]
    if "content" in fields:
        node.content = payload.content
    if "anchor_type" in fields:
        if payload.anchor_type not in ANCHOR_TYPES:
            raise ApiError("VALIDATION_ERROR", f"anchor_type 只能是 {', '.join(ANCHOR_TYPES)}", 400)
        node.anchor_type = payload.anchor_type
    if "anchor_value" in fields:
        node.anchor_value = payload.anchor_value or {}
    if "sort_order" in fields and payload.sort_order is not None:
        node.sort_order = int(payload.sort_order)

    if "parent_id" in fields:
        new_parent_id = payload.parent_id
        parent = None
        if new_parent_id is not None:
            parent = db.get(Node, new_parent_id)
            if parent is None or parent.doc_id != node.doc_id:
                raise ApiError("PARENT_NOT_FOUND", "父节点不存在，或不属于该文档", 404)
            # 从新父节点一路往上走，如果碰到自己，说明要成环
            cur: Node | None = parent
            while cur is not None:
                if cur.id == node.id:
                    raise ApiError("TREE_CYCLE", "不能把节点挂到它自己或它的子孙节点下", 400)
                cur = db.get(Node, cur.parent_id) if cur.parent_id is not None else None

        node.parent_id = new_parent_id
        node.level = (parent.level + 1) if parent is not None else 0
        node.sort_order = _next_sort(db, node.doc_id, new_parent_id)
        _recompute_levels(db, node)

    node.updated_at = now_iso()
    db.commit()
    return node_subtree(db, node)


@router.delete("/{node_id}", status_code=204)
def delete_node(node_id: int, cascade: bool = True, db: Session = Depends(get_db)):
    node = _get_node_or_404(db, node_id)
    if not cascade:
        # 不级联：把直接子节点提到被删节点的上一级
        kids = db.execute(select(Node).where(Node.parent_id == node.id)).scalars().all()
        for k in kids:
            k.parent_id = node.parent_id
            k.level = node.level
        db.flush()
    # 数据库外键 ON DELETE CASCADE 负责删子树
    db.delete(node)
    db.commit()
    return Response(status_code=204)
