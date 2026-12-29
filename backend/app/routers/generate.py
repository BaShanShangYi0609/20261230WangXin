"""生成接口：/api/generate/teaching（教材）、/api/generate/mermaid（流程图）。"""
import re

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..errors import ApiError
from ..models import Diagram, Document, GenerationLog, Node, Textbook
from ..schemas import MermaidOut, MermaidReq, TeachingOut, TeachingReq
from ..ser import diagram_out, textbook_out
from ..services import llm, mermaid_util
from ..services.exporter import TEMPLATES, clean_markdown
from ..services.prompts import (
    CODE_TEACHING_SYSTEM,
    MERMAID_SYSTEM,
    TEACHING_SYSTEM,
    build_teaching_user_prompt,
)
from ..utils import clip, now_iso

router = APIRouter(prefix="/api/generate", tags=["generate"])

MATERIAL_LIMIT = 12000
CODE_MATERIAL_LIMIT = 32000


def _children_map(db: Session, doc_id: int) -> dict[int | None, list[Node]]:
    rows = db.execute(
        select(Node).where(Node.doc_id == doc_id).order_by(Node.level, Node.sort_order, Node.id)
    ).scalars().all()
    out: dict[int | None, list[Node]] = {}
    for r in rows:
        out.setdefault(r.parent_id, []).append(r)
    return out


def _node_material(db: Session, node: Node, limit: int = MATERIAL_LIMIT) -> str:
    """单节点素材：标题 + 内容 + 直接子节点标题（给模型一个结构提示）。

    代码项目的文件 / 文件夹节点下面挂着函数代码块，把它们的代码正文也带上，避免只看到文件名。
    """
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
    """以 root 为根的整棵子树，按章节顺序拼成 Markdown 风格素材。"""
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
    """只列文档的节点标题，给「按主题生成」当参考资料目录。"""
    rows = db.execute(
        select(Node).where(Node.doc_id == doc_id).order_by(Node.level, Node.sort_order, Node.id).limit(limit)
    ).scalars().all()
    return "\n".join("  " * r.level + f"- {r.title}" for r in rows)


@router.post("/teaching", response_model=TeachingOut)
def generate_teaching(payload: TeachingReq, db: Session = Depends(get_db)):
    src = (payload.source or "node").strip().lower()
    if src not in ("node", "subtree", "document", "topic"):
        raise ApiError("VALIDATION_ERROR", "source 只能是 node / subtree / document / topic", 400)
    if src in ("node", "subtree") and payload.node_id is None:
        raise ApiError("VALIDATION_ERROR", f"source={src} 时必须传 node_id", 400)
    if src == "document" and payload.doc_id is None:
        raise ApiError("VALIDATION_ERROR", "source=document 时必须传 doc_id", 400)
    if src == "topic" and not (payload.topic or "").strip():
        raise ApiError("VALIDATION_ERROR", "source=topic 时必须传 topic（主题）", 400)
    template = payload.template if payload.template in TEMPLATES else None
    if template is None:
        raise ApiError("VALIDATION_ERROR", f"template 只能是 {' / '.join(TEMPLATES)}", 400)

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
        raise ApiError("VALIDATION_ERROR", "所选范围没有可用素材（节点内容为空），可以改选整份文档或直接填主题", 400)

    code_mode = doc is not None and doc.doc_type == "code"
    requirement = (payload.requirement or "").strip()[:2000]
    user_prompt = build_teaching_user_prompt(
        material,
        scope_label=scope_label,
        grade=payload.options.grade,
        max_words=payload.options.max_words,
        with_diagrams=payload.options.with_diagrams,
        code_mode=code_mode,
        requirement=requirement,
    )
    system_prompt = CODE_TEACHING_SYSTEM if code_mode else TEACHING_SYSTEM
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    prompt_text = llm.prompt_to_text(messages)
    model = settings.deepseek_model

    try:
        # 解析要用的 AI：请求里指定的 provider_id → 默认提供商 → .env DeepSeek
        provider = llm.resolve_provider(db, payload.provider_id)
        model = provider.model
        content, meta = llm.chat_completion(messages, provider=provider, temperature=0.5, max_tokens=4000)
    except ApiError as exc:
        db.add(
            GenerationLog(
                doc_id=doc.id if doc else None,
                node_id=node.id if node else None,
                kind="teaching",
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
            title = "未命名教材"
    title = clip(title, 60)

    now = now_iso()
    tb = Textbook(
        doc_id=doc.id if doc else None,
        source_node_id=node.id if node else None,
        title=title,
        template=template,
        markdown=md,
        created_at=now,
        updated_at=now,
    )
    db.add(tb)
    db.flush()

    log = GenerationLog(
        doc_id=doc.id if doc else None,
        node_id=node.id if node else None,
        textbook_id=tb.id,
        kind="teaching",
        prompt=prompt_text,
        result=md,
        model=str(meta.get("model") or model),
        status="ok",
        error=None,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(tb)
    db.refresh(log)
    return {"textbook": textbook_out(tb), "markdown": md, "generation_id": log.id}


# ---------------- 流程图（Mermaid） ----------------


@router.post("/mermaid", response_model=MermaidOut)
def generate_mermaid(payload: MermaidReq, db: Session = Depends(get_db)):
    """把节点 / 教材 / 一段文字转成 Mermaid 图。

    来源优先级：node_id > textbook_id > source_text。
    模型输出不是合法 mermaid 时不会报错，而是 valid=false、把原文存进 mermaid_source 让用户改。
    """
    dtype = (payload.mermaid_type or "auto").strip().lower()
    if dtype not in ("auto", "flowchart", "sequence"):
        raise ApiError("VALIDATION_ERROR", "mermaid_type 只能是 auto / flowchart / sequence", 400)

    node: Node | None = None
    tb: Textbook | None = None
    doc_id: int | None = payload.doc_id
    if doc_id is not None and db.get(Document, doc_id) is None:
        raise ApiError("DOC_NOT_FOUND", f"文档 {doc_id} 不存在", 404)

    if payload.node_id is not None:
        node = db.get(Node, payload.node_id)
        if node is None:
            raise ApiError("NODE_NOT_FOUND", f"节点 {payload.node_id} 不存在", 404)
        doc_id = node.doc_id
        doc_row = db.get(Document, doc_id)
        mat_limit = CODE_MATERIAL_LIMIT if doc_row is not None and doc_row.doc_type == "code" else MATERIAL_LIMIT
        material = _node_material(db, node, limit=mat_limit)
    elif payload.textbook_id is not None:
        tb = db.get(Textbook, payload.textbook_id)
        if tb is None:
            raise ApiError("TEXTBOOK_NOT_FOUND", f"教材 {payload.textbook_id} 不存在", 404)
        doc_id = tb.doc_id
        material = tb.markdown or ""
    else:
        material = (payload.source_text or "").strip()

    if not material.strip():
        raise ApiError(
            "VALIDATION_ERROR",
            "没有可用的内容：请先在知识树里选中一个节点选「当前节点」，或选一份教材，或直接手填一段文字",
            400,
        )
    doc = db.get(Document, doc_id) if doc_id is not None else None
    code_mode = doc is not None and doc.doc_type == "code"
    material = material.strip()[: (CODE_MATERIAL_LIMIT if code_mode else 6000)]
    requirement = (payload.requirement or "").strip()[:2000]

    if code_mode and dtype == "flowchart":
        kind_hint = (
            "画成代码执行流程图（第一行用 flowchart TD）：按程序执行顺序组织，"
            "写清入口、硬件/变量初始化、setup / loop 或主函数、函数调用、条件分支、循环和结束；节点文字写函数名或关键语句"
        )
    elif code_mode and dtype == "auto":
        kind_hint = (
            "画成代码执行流程图（第一行用 flowchart TD，除非明显在讲多个对象的交互才用时序图）："
            "按程序执行顺序组织，覆盖主要函数调用、条件分支、循环和硬件初始化"
        )
    elif code_mode and dtype == "sequence":
        kind_hint = "画成函数调用时序图（第一行用 sequenceDiagram）：体现主要函数 / 模块之间的调用顺序"
    else:
        kind_hint = {
            "flowchart": "画成流程图（第一行用 flowchart TD，步骤按先后顺序排列）",
            "sequence": "画成时序图（第一行用 sequenceDiagram，参与者用中文名）",
            "auto": "根据内容自动选择流程图（flowchart TD）或时序图（sequenceDiagram）",
        }[dtype]
    req_block = f"\n\n【用户自定义要求（优先满足）】\n{requirement}" if requirement else ""
    user_prompt = f"请把下面的内容{kind_hint}。{req_block}\n\n===== 内容开始 =====\n{material}\n===== 内容结束 ====="
    messages = [{"role": "system", "content": MERMAID_SYSTEM}, {"role": "user", "content": user_prompt}]
    prompt_text = llm.prompt_to_text(messages)
    model = settings.deepseek_model

    try:
        provider = llm.resolve_provider(db, payload.provider_id)
        model = provider.model
        content, meta = llm.chat_completion(messages, provider=provider, temperature=0.3, max_tokens=2000)
    except ApiError as exc:
        db.add(
            GenerationLog(
                doc_id=doc_id,
                node_id=node.id if node else None,
                textbook_id=tb.id if tb else None,
                kind="mermaid",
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

    if not (content or "").strip():
        raise ApiError("LLM_EMPTY_REPLY", "模型返回了空内容，没有保存空图，请稍后重试", 502)

    src = mermaid_util.extract_mermaid(content)
    if src is None:
        valid = False
        message = "模型没有按 ```mermaid 代码块格式输出，已把原文放进编辑框；可以手动改成以 flowchart TD 开头，或者点「生成流程图」重试"
        src = (content or "").strip()[:4000] or "flowchart TD\n  A[\"空回复\"]"
    else:
        valid, message = mermaid_util.validate_mermaid(src)
        if not valid:
            message = f"{message}。已放进编辑框，可以手动修改后再渲染"

    now = now_iso()
    d_type = payload.mermaid_type if payload.mermaid_type in ("flowchart", "sequence") else mermaid_util.infer_diagram_type(src)
    existing = 0
    max_sort = 0
    if doc_id is not None:
        existing = db.scalar(
            select(func.count()).select_from(Diagram).where(Diagram.doc_id == doc_id, Diagram.diagram_type == d_type)
        ) or 0
        max_sort = db.scalar(
            select(func.max(Diagram.sort_order)).where(Diagram.doc_id == doc_id, Diagram.diagram_type == d_type)
        ) or 0
    diagram_name = (payload.name or "").strip()[:120] or f"{'时序图' if d_type == 'sequence' else '流程图'} {existing + 1}"
    row = Diagram(
        doc_id=doc_id,
        name=diagram_name,
        sort_order=max_sort + 1,
        node_id=node.id if node else None,
        textbook_id=tb.id if tb else None,
        diagram_type=d_type,
        mermaid_source=src,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()

    log = GenerationLog(
        doc_id=doc_id,
        node_id=node.id if node else None,
        textbook_id=tb.id if tb else None,
        kind="mermaid",
        prompt=prompt_text,
        result=content or "",
        model=str(meta.get("model") or model),
        status="ok",
        error=None,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(row)
    return {"diagram": diagram_out(row), "valid": valid, "message": message}
