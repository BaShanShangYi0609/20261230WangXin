"""知识树（AI 生成的 Markdown 横向树）草稿的增删改查 /api/trees。生成走 /api/generate/tree。"""
import re

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..errors import ApiError
from ..models import Document, Export, GenerationLog, KnowledgeTree, Node, Note, Textbook
from ..schemas import (
    GenerateKnowledgeTreeOut,
    GenerateKnowledgeTreeReq,
    KnowledgeTreeCreate,
    KnowledgeTreeList,
    KnowledgeTreeOut,
    KnowledgeTreeUpdate,
    TreeLinksOut,
    TreeLinksReq,
)
from ..services import links as link_service
from ..services import llm
from ..services.cleanup import remove_files_best_effort
from ..services.exporter import clean_markdown
from ..services.prompts import TREE_SYSTEM, build_tree_user_prompt
from ..utils import clip, now_iso

router = APIRouter(tags=["knowledge-trees"])

MATERIAL_LIMIT = 10000
CODE_MATERIAL_LIMIT = 32000


def tree_out(t: KnowledgeTree) -> dict:
    return {
        "id": t.id,
        "doc_id": t.doc_id,
        "source_node_id": t.source_node_id,
        "title": t.title,
        "markdown": t.markdown,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
    }


def _get_or_404(db: Session, tree_id: int) -> KnowledgeTree:
    t = db.get(KnowledgeTree, tree_id)
    if t is None:
        raise ApiError("TREE_NOT_FOUND", f"知识树 {tree_id} 不存在", 404)
    return t


def _children_map(db: Session, doc_id: int) -> dict[int | None, list[Node]]:
    rows = db.execute(
        select(Node).where(Node.doc_id == doc_id).order_by(Node.level, Node.sort_order, Node.id)
    ).scalars().all()
    out: dict[int | None, list[Node]] = {}
    for r in rows:
        out.setdefault(r.parent_id, []).append(r)
    return out


def _node_material(db: Session, node: Node, limit: int = MATERIAL_LIMIT) -> str:
    kids = db.execute(
        select(Node).where(Node.parent_id == node.id).order_by(Node.sort_order, Node.id)
    ).scalars().all()
    parts = [f"# {node.title}"]
    if node.content:
        parts.append(node.content)
    if kids:
        if node.anchor_type == "code_block":
            for k in kids[:80]:
                parts.append(f"## {k.title}\n{k.content or ''}".strip())
        else:
            parts.append("包含小节：" + "、".join(k.title for k in kids))
    return "\n".join(parts)[:limit]


def _subtree_material(db: Session, root: Node, limit: int = MATERIAL_LIMIT) -> str:
    cmap = _children_map(db, root.doc_id)
    parts: list[str] = []
    total = 0
    stack: list[tuple[Node, int]] = [(root, 1)]
    while stack:
        n, depth = stack.pop()
        chunk = (f"{'#' * min(depth, 4)} {n.title}\n{n.content or ''}").strip()
        if total + len(chunk) > limit:
            parts.append("…（素材较长，后面省略）")
            break
        parts.append(chunk)
        total += len(chunk)
        for k in reversed(cmap.get(n.id, [])):
            stack.append((k, depth + 1))
    return "\n\n".join(parts)


def _document_material(db: Session, doc_id: int, limit: int = MATERIAL_LIMIT) -> str:
    cmap = _children_map(db, doc_id)
    parts: list[str] = []
    total = 0
    for root in cmap.get(None, []):
        chunk = _subtree_material(db, root, limit=max(500, limit - total))
        if total + len(chunk) > limit:
            parts.append("…（素材较长，后面省略）")
            break
        parts.append(chunk)
        total += len(chunk)
    return "\n\n".join(parts)[: limit + 200]


def _doc_outline(db: Session, doc_id: int, limit: int = 60) -> str:
    rows = db.execute(
        select(Node).where(Node.doc_id == doc_id).order_by(Node.level, Node.sort_order, Node.id).limit(limit)
    ).scalars().all()
    return "\n".join("  " * r.level + f"- {r.title}" for r in rows)


# ---------------- CRUD ----------------


@router.get("/api/trees", response_model=KnowledgeTreeList)
def list_trees(doc_id: int | None = None, db: Session = Depends(get_db)):
    q = select(KnowledgeTree).order_by(KnowledgeTree.updated_at.desc(), KnowledgeTree.id.desc())
    if doc_id is not None:
        q = q.where(KnowledgeTree.doc_id == doc_id)
    rows = db.execute(q.limit(100)).scalars().all()
    return {"items": [tree_out(t) for t in rows]}


@router.post("/api/trees", response_model=KnowledgeTreeOut, status_code=201)
def create_tree(payload: KnowledgeTreeCreate, db: Session = Depends(get_db)):
    title = (payload.title or "").strip()
    if not title:
        raise ApiError("VALIDATION_ERROR", "title 不能为空", 400)
    if payload.doc_id is not None and db.get(Document, payload.doc_id) is None:
        raise ApiError("DOC_NOT_FOUND", f"文档 {payload.doc_id} 不存在", 404)
    if payload.source_node_id is not None and db.get(Node, payload.source_node_id) is None:
        raise ApiError("NODE_NOT_FOUND", f"节点 {payload.source_node_id} 不存在", 404)
    now = now_iso()
    row = KnowledgeTree(
        doc_id=payload.doc_id,
        source_node_id=payload.source_node_id,
        title=title[:120],
        markdown=payload.markdown or "",
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return tree_out(row)


@router.get("/api/trees/{tree_id}", response_model=KnowledgeTreeOut)
def get_tree(tree_id: int, db: Session = Depends(get_db)):
    return tree_out(_get_or_404(db, tree_id))


@router.put("/api/trees/{tree_id}", response_model=KnowledgeTreeOut)
def update_tree(tree_id: int, payload: KnowledgeTreeUpdate, db: Session = Depends(get_db)):
    row = _get_or_404(db, tree_id)
    fields = payload.model_fields_set
    if "title" in fields:
        title = (payload.title or "").strip()
        if not title:
            raise ApiError("VALIDATION_ERROR", "title 不能为空", 400)
        row.title = title[:120]
    if "markdown" in fields:
        row.markdown = payload.markdown or ""
    row.updated_at = now_iso()
    db.commit()
    db.refresh(row)
    return tree_out(row)


@router.delete("/api/trees/{tree_id}", status_code=204)
def delete_tree(tree_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, tree_id)
    export_rows = list(db.scalars(select(Export).where(Export.tree_id == tree_id)))
    export_paths = [e.output_path for e in export_rows if e.output_path]
    for export_row in export_rows:
        db.delete(export_row)
    for note in db.scalars(select(Note).where(Note.target_type == "tree", Note.target_id == tree_id)):
        db.delete(note)
    db.delete(row)
    db.commit()
    remove_files_best_effort(export_paths, reason=f"知识树 {tree_id} 已删除")
    return Response(status_code=204)


# ---------------- 知识点 ↔ 原文 / 教材 对应位置 ----------------


@router.post("/api/trees/{tree_id}/links", response_model=TreeLinksOut)
def tree_links(tree_id: int, payload: TreeLinksReq | None = None, db: Session = Depends(get_db)):
    """给知识树每个节点匹配原文块与教材段落的位置（只读，不改库）。

    请求体可以带 `nodes: [{id, text}]`（前端传当前编辑中的节点，避免和未保存的 Markdown 不一致）；
    不带就按库里保存的 markdown 解析。
    """
    row = _get_or_404(db, tree_id)
    nodes: list[dict] = []
    if payload is not None and payload.nodes:
        nodes = [n.model_dump() for n in payload.nodes if (n.id or "").strip()]
    if not nodes:
        nodes = link_service.parse_tree_nodes(row.markdown)
    mapped = link_service.build_links(db, row, nodes)
    return {"tree_id": row.id, "doc_id": row.doc_id, "nodes": mapped}


# ---------------- 生成 ----------------


@router.post("/api/generate/tree", response_model=GenerateKnowledgeTreeOut)
def generate_tree(payload: GenerateKnowledgeTreeReq, db: Session = Depends(get_db)):
    """按用户给定的提示词骨架（TREE_SYSTEM）生成一份深度知识树草稿。

    来源：node（当前节点）/ subtree（节点及子节点）/ document（整份文档）/ textbook（某份教材）/ topic（自定义主题）。
    """
    src = (payload.source or "node").strip().lower()
    if src not in ("node", "subtree", "document", "textbook", "topic"):
        raise ApiError("VALIDATION_ERROR", "source 只能是 node / subtree / document / textbook / topic", 400)
    if src in ("node", "subtree") and payload.node_id is None:
        raise ApiError("VALIDATION_ERROR", f"source={src} 时必须传 node_id", 400)
    if src == "document" and payload.doc_id is None:
        raise ApiError("VALIDATION_ERROR", "source=document 时必须传 doc_id", 400)
    if src == "textbook" and payload.textbook_id is None:
        raise ApiError("VALIDATION_ERROR", "source=textbook 时必须传 textbook_id", 400)
    if src == "topic" and not (payload.topic or "").strip():
        raise ApiError("VALIDATION_ERROR", "source=topic 时必须传 topic（主题）", 400)

    doc: Document | None = None
    node: Node | None = None
    if src in ("node", "subtree"):
        node = db.get(Node, payload.node_id)
        if node is None:
            raise ApiError("NODE_NOT_FOUND", f"节点 {payload.node_id} 不存在", 404)
        doc = db.get(Document, node.doc_id)
        mat_limit = CODE_MATERIAL_LIMIT if doc is not None and doc.doc_type == "code" else MATERIAL_LIMIT
        if src == "node":
            material = _node_material(db, node, limit=mat_limit)
            scope_label = f"节点《{node.title}》"
        else:
            material = _subtree_material(db, node, limit=mat_limit)
            scope_label = f"节点《{node.title}》及其全部子节点"
    elif src == "document":
        doc = db.get(Document, payload.doc_id)
        if doc is None:
            raise ApiError("DOC_NOT_FOUND", f"文档 {payload.doc_id} 不存在", 404)
        is_code_doc = doc.doc_type == "code"
        material = _document_material(db, doc.id, limit=CODE_MATERIAL_LIMIT if is_code_doc else MATERIAL_LIMIT)
        scope_label = f"代码项目《{doc.filename}》" if is_code_doc else f"文档《{doc.filename}》的整棵知识树"
    elif src == "textbook":
        tb = db.get(Textbook, payload.textbook_id)
        if tb is None:
            raise ApiError("TEXTBOOK_NOT_FOUND", f"教材 {payload.textbook_id} 不存在", 404)
        if tb.doc_id is not None:
            doc = db.get(Document, tb.doc_id)
        material = tb.markdown or ""
        scope_label = f"教材《{tb.title}》"
    else:
        if payload.doc_id is not None:
            doc = db.get(Document, payload.doc_id)
        material = f"主题：{payload.topic.strip()}"
        if doc is not None:
            outline = _doc_outline(db, doc.id)
            if outline:
                material += f"\n\n参考目录（来自《{doc.filename}》，只列标题，可按需取用）：\n{outline}"
        scope_label = "用户自定义主题"

    if not (material or "").strip():
        raise ApiError("VALIDATION_ERROR", "所选范围没有可用素材（内容为空），可以换个来源或直接用「自定义主题」", 400)

    code_mode = doc is not None and doc.doc_type == "code" and src != "topic"
    material = material.strip()[: (CODE_MATERIAL_LIMIT if code_mode else MATERIAL_LIMIT)]
    requirement = (payload.requirement or "").strip()[:2000]
    user_prompt = build_tree_user_prompt(
        material, scope_label=scope_label, code_mode=code_mode, requirement=requirement
    )
    messages = [{"role": "system", "content": TREE_SYSTEM}, {"role": "user", "content": user_prompt}]
    prompt_text = llm.prompt_to_text(messages)
    model = settings.deepseek_model

    try:
        provider = llm.resolve_provider(db, payload.provider_id)
        model = provider.model
        content, meta = llm.chat_completion(messages, provider=provider, temperature=0.4, max_tokens=4000)
    except ApiError as exc:
        db.add(
            GenerationLog(
                doc_id=doc.id if doc else None,
                node_id=node.id if node else None,
                kind="tree",
                prompt=prompt_text,
                result="",
                model=model,
                status="error",
                error=f"{exc.code}: {exc.message}"[:500],
                created_at=now_iso(),
            )
        )
        db.commit()
        raise

    md = clean_markdown(content)
    if not md.strip():
        raise ApiError("LLM_ERROR", "模型返回了空内容，请重试", 502)

    title = (payload.title or "").strip()
    if not title:
        m = re.search(r"^#\s+(.+)$", md, re.M)
        if m:
            title = m.group(1).strip()
        elif payload.topic:
            title = payload.topic.strip()
        elif node is not None:
            title = node.title
        else:
            title = "知识树"
    title = clip(title, 60)

    now = now_iso()
    row = KnowledgeTree(
        doc_id=doc.id if doc else None,
        source_node_id=node.id if node else None,
        title=title,
        markdown=md,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()

    log = GenerationLog(
        doc_id=doc.id if doc else None,
        node_id=node.id if node else None,
        kind="tree",
        prompt=prompt_text,
        result=md,
        model=str(meta.get("model") or model),
        status="ok",
        error=None,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(row)
    return {"tree": tree_out(row), "markdown": md, "generation_id": log.id}
