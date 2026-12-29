"""ORM 对象 → 接口 JSON 的转换与树形组装。"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Asset, ChatMessage, ChatSession, Diagram, Document, Node, Note, Textbook


def doc_out(doc: Document, node_count: int = 0) -> dict:
    return {
        "id": doc.id,
        "filename": doc.filename,
        "doc_type": doc.doc_type,
        "file_size": doc.file_size,
        "page_count": doc.page_count,
        "parse_status": doc.parse_status,
        "parse_error": doc.parse_error,
        "preview_url": f"/api/documents/{doc.id}/preview.html" if doc.preview_path else None,
        "uploaded_at": doc.uploaded_at,
        "node_count": node_count,
    }


def asset_out(asset: Asset) -> dict:
    return {
        "id": asset.id,
        "doc_id": asset.doc_id,
        "type": asset.type,
        "url": f"/api/assets/{asset.id}",
        "mime": asset.mime,
        "width": asset.width,
        "height": asset.height,
        "ocr_text": asset.ocr_text,
        "created_at": asset.created_at,
    }


def node_to_dict(node: Node) -> dict:
    return {
        "id": node.id,
        "doc_id": node.doc_id,
        "parent_id": node.parent_id,
        "title": node.title,
        "content": node.content,
        "anchor_type": node.anchor_type,
        "anchor_value": node.anchor_value or {},
        "asset_id": node.asset_id,
        "level": node.level,
        "sort_order": node.sort_order,
        "source": node.source,
        "children": [],
    }


def build_tree_map(rows: list[Node]) -> tuple[list[dict], dict[int, dict]]:
    """把扁平节点列表组装成嵌套树。rows 需按 level, sort_order, id 排好序。"""
    items = {r.id: node_to_dict(r) for r in rows}
    roots: list[dict] = []
    for r in rows:
        d = items[r.id]
        if r.parent_id is not None and r.parent_id in items:
            items[r.parent_id]["children"].append(d)
        else:
            roots.append(d)
    return roots, items


def doc_tree_rows(db: Session, doc_id: int) -> list[Node]:
    return list(
        db.execute(
            select(Node)
            .where(Node.doc_id == doc_id)
            .order_by(Node.level, Node.sort_order, Node.id)
        )
        .scalars()
        .all()
    )


def node_subtree(db: Session, node: Node) -> dict:
    """返回以 node 为根的子树（含 children）。"""
    roots, items = build_tree_map(doc_tree_rows(db, node.doc_id))
    return items[node.id]


def textbook_out(tb: Textbook) -> dict:
    return {
        "id": tb.id,
        "doc_id": tb.doc_id,
        "source_node_id": tb.source_node_id,
        "title": tb.title,
        "template": tb.template,
        "markdown": tb.markdown,
        "created_at": tb.created_at,
        "updated_at": tb.updated_at,
    }


def chat_session_out(s: ChatSession) -> dict:
    return {"id": s.id, "title": s.title, "created_at": s.created_at, "updated_at": s.updated_at}


def chat_message_out(m: ChatMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "created_at": m.created_at}


def diagram_out(d: Diagram) -> dict:
    return {
        "id": d.id,
        "doc_id": d.doc_id,
        "name": d.name or "",
        "sort_order": d.sort_order or 0,
        "node_id": d.node_id,
        "textbook_id": d.textbook_id,
        "diagram_type": d.diagram_type,
        "mermaid_source": d.mermaid_source,
        "created_at": d.created_at,
        "updated_at": d.updated_at,
    }


def note_out(n: Note) -> dict:
    return {
        "id": n.id,
        "doc_id": n.doc_id,
        "quote": n.quote,
        "content": n.content,
        "source": n.source,
        "target_type": n.target_type or "document",
        "target_id": n.target_id if n.target_id is not None else (n.doc_id if (n.target_type or "document") == "document" else None),
        "section_key": n.section_key or "",
        "section_title": n.section_title or "",
        "created_at": n.created_at,
    }
