"""规则建树：把解析得到的 blocks（带锚点的文本块）变成节点规格，再写进 nodes 表。

规则：
- docx / pdf：按标题层级挂（h1 是章，h2 是节…）；没有标题就整个文档一个根节点，锚定第一个块。
- pptx：一页一个目录节点，只用这页幻灯片自己的标题（没有标题才退回「第N页」），不再展开正文文本框。
- image：整图一个根节点。
每个节点的 content = 标题 + 它下面直到下一个同级/更高级标题前的正文（≤4000 字），供后续生成用。
"""
import re
from dataclasses import dataclass, field
from typing import Optional

from ..models import Node
from ..utils import clip, now_iso

CONTENT_LIMIT = 4000


@dataclass
class NodeSpec:
    title: str
    content: str
    anchor_type: str
    anchor_value: dict
    asset_id: Optional[int] = None
    children: list["NodeSpec"] = field(default_factory=list)


def _join_text(blocks: list[dict]) -> str:
    return "\n".join(b["text"] for b in blocks if b.get("text")).strip()[:CONTENT_LIMIT]


def _title(text: str, n: int) -> str:
    return clip(text, n)


def _spec_from_block(b: dict, title_limit: int = 80) -> NodeSpec:
    return NodeSpec(
        title=_title(b.get("text") or "", title_limit) or "未命名",
        content=(b.get("text") or "")[:CONTENT_LIMIT],
        anchor_type=b.get("anchor_type") or "virtual",
        anchor_value=b.get("anchor_value") or {},
        asset_id=b.get("asset_id"),
    )


def build_tree(blocks: list[dict], doc_type: str, doc_title: str) -> list[NodeSpec]:
    if not blocks:
        return [NodeSpec(title=doc_title, content="", anchor_type="virtual", anchor_value={})]
    if doc_type == "pptx":
        return _build_pptx(blocks)
    if doc_type == "image":
        return _build_image(blocks, doc_title)
    if doc_type == "code":
        return _build_code(blocks, doc_title)
    return _build_by_heading(blocks, doc_title)  # docx / pdf


def _build_code(blocks: list[dict], doc_title: str) -> list[NodeSpec]:
    """代码项目：项目 → 文件夹 → 文件 → 函数/代码块。文件夹节点锚到它下面第一个代码块。"""
    grouped: dict[int, dict] = {}
    order: list[int] = []
    for b in blocks:
        fi = b.get("file_idx")
        if not isinstance(fi, int):
            fi = 0
        if fi not in grouped:
            grouped[fi] = {
                "file_idx": fi,
                "file": b.get("file") or f"file-{fi}",
                "lang": b.get("file_lang") or "",
                "chunks": [],
            }
            order.append(fi)
        grouped[fi]["chunks"].append(b)

    root: dict = {"folders": {}, "files": []}
    for fi in order:
        info = grouped[fi]
        parts = [p for p in str(info["file"]).replace("\\", "/").split("/") if p and p not in (".", "..")]
        if not parts:
            parts = [f"file-{fi}"]
        info["name"] = parts[-1]
        cur = root
        for folder in parts[:-1]:
            cur = cur["folders"].setdefault(folder, {"name": folder, "folders": {}, "files": []})
        cur["files"].append(info)

    def line_count(info: dict) -> int:
        ends = [int(c.get("end_line") or 0) for c in info["chunks"]]
        return max(ends) if ends else 0

    def file_spec(info: dict) -> NodeSpec:
        chunks = info["chunks"]
        first = chunks[0]
        kids = []
        for c in chunks:
            name = c.get("chunk_title") or "代码块"
            title = f"{name}（L{c.get('start_line')}–L{c.get('end_line')}）"
            kids.append(
                NodeSpec(
                    title=clip(title, 100),
                    content=(c.get("text") or "")[:CONTENT_LIMIT],
                    anchor_type=c.get("anchor_type") or "code_block",
                    anchor_value=c.get("anchor_value") or {},
                )
            )
        lang = info.get("lang") or "文本"
        head_title = f"{info['name']}（{lang}）"
        return NodeSpec(
            title=clip(head_title, 80),
            content=f"文件 {info['file']}（{lang}，{line_count(info)} 行）",
            anchor_type=first.get("anchor_type") or "code_block",
            anchor_value=first.get("anchor_value") or {},
            children=kids,
        )

    def folder_spec(folder: dict, prefix: str) -> NodeSpec:
        path = f"{prefix}/{folder['name']}".strip("/")
        children: list[NodeSpec] = []
        for sub in folder["folders"].values():
            children.append(folder_spec(sub, path))
        for info in folder["files"]:
            children.append(file_spec(info))
        n_files = sum(_count_files(sub) for sub in folder["folders"].values()) + len(folder["files"])
        first = children[0] if children else None
        return NodeSpec(
            title=clip(folder["name"], 80),
            content=f"文件夹 {path}，含 {n_files} 个文件",
            anchor_type=first.anchor_type if first else "virtual",
            anchor_value=first.anchor_value if first else {},
            children=children,
        )

    children: list[NodeSpec] = []
    for sub in root["folders"].values():
        children.append(folder_spec(sub, ""))
    for info in root["files"]:
        children.append(file_spec(info))

    total_files = len(order)
    total_lines = sum(line_count(grouped[fi]) for fi in order)
    file_list = "\n".join(
        f"- {grouped[fi]['file']}（{grouped[fi]['lang'] or '文本'}，{line_count(grouped[fi])} 行）" for fi in order
    )
    first_spec = children[0] if children else None
    return [
        NodeSpec(
            title=clip(doc_title, 80),
            content=f"代码项目：{total_files} 个文件，共 {total_lines} 行\n文件清单：\n{file_list}",
            anchor_type=first_spec.anchor_type if first_spec else "virtual",
            anchor_value=first_spec.anchor_value if first_spec else {},
            children=children,
        )
    ]


def _count_files(folder: dict) -> int:
    return len(folder["files"]) + sum(_count_files(sub) for sub in folder["folders"].values())


def _build_by_heading(blocks: list[dict], doc_title: str) -> list[NodeSpec]:
    heads = [(i, b) for i, b in enumerate(blocks) if b.get("kind") == "heading"]
    if not heads:
        first = blocks[0]
        return [
            NodeSpec(
                title=doc_title,
                content=_join_text(blocks),
                anchor_type=first.get("anchor_type") or "virtual",
                anchor_value=first.get("anchor_value") or {},
                asset_id=first.get("asset_id"),
            )
        ]

    roots: list[NodeSpec] = []
    stack: list[tuple[int, NodeSpec]] = []  # (标题级别, 节点)
    for n, (i, b) in enumerate(heads):
        level = int(b.get("level") or 1)
        next_head = heads[n + 1][0] if n + 1 < len(heads) else len(blocks)
        body = [b] + [x for x in blocks[i + 1 : next_head] if x.get("kind") != "heading"]
        content = _join_text(body)
        spec = NodeSpec(
            title=_title(b.get("text") or "", 80) or doc_title,
            content=content,
            anchor_type=b.get("anchor_type") or "docx_para",
            anchor_value=b.get("anchor_value") or {},
            asset_id=b.get("asset_id"),
        )
        while stack and stack[-1][0] >= level:
            stack.pop()
        if stack:
            stack[-1][1].children.append(spec)
        else:
            roots.append(spec)
        stack.append((level, spec))
    return roots


def _build_pptx(blocks: list[dict]) -> list[NodeSpec]:
    # 原文目录只列每页标题；正文仍完整保留在预览画布中，不拆成目录子节点。
    slides: dict[int, dict] = {}
    for b in blocks:
        av = b.get("anchor_value") or {}
        si = av.get("slide_index", 0)
        if not isinstance(si, int):
            continue
        item = slides.setdefault(si, {"title": "", "block": None})
        if b.get("kind") == "slide_title":
            if not item["title"]:
                item["title"] = _title(b.get("text") or "", 80)
                item["block"] = b
        elif item["block"] is None:
            # 兼容升级前保存的 parse_meta：没有识别过标题时取该页第一段文字兜底。
            item["block"] = b
    roots: list[NodeSpec] = []
    seen_titles: set[str] = set()
    for si in sorted(slides):
        item = slides[si]
        b = item["block"] or {}
        title = item["title"] or _title(b.get("text") or "", 80) or f"第{si + 1}页"
        # 多页共用同一个标题时，目录只保留第一次出现的位置，点它自然定位到第一张。
        title_key = re.sub(r"\s+", "", title).casefold()
        if title_key in seen_titles:
            continue
        seen_titles.add(title_key)
        roots.append(
            NodeSpec(
                title=title,
                content="",
                anchor_type=b.get("anchor_type") or "pptx_shape",
                anchor_value=b.get("anchor_value") or {"slide_index": si},
            )
        )
    return roots


def _build_image(blocks: list[dict], doc_title: str) -> list[NodeSpec]:
    b = blocks[0]
    text = b.get("text") or ""
    root = NodeSpec(
        title=_title(text, 30) or doc_title,
        content=(text or doc_title)[:CONTENT_LIMIT],
        anchor_type="image_bbox",
        anchor_value=b.get("anchor_value") or {},
        asset_id=b.get("asset_id"),
    )
    # OCR 识别出的每一行文字各成一个子节点，点它就在图上框出对应区域
    for l in blocks[1:]:
        if l.get("kind") != "ocr_line":
            continue
        t = (l.get("text") or "").strip()
        if not t:
            continue
        root.children.append(
            NodeSpec(
                title=_title(t, 40) or "文字行",
                content=t[:CONTENT_LIMIT],
                anchor_type="image_bbox",
                anchor_value=l.get("anchor_value") or {},
                asset_id=l.get("asset_id"),
            )
        )
    return [root]


def insert_specs(db, doc_id: int, specs: list[NodeSpec], parent_id: int | None = None, level: int = 0, source: str = "rule") -> list[Node]:
    """递归把 NodeSpec 写进 nodes 表（只 flush 不 commit，由调用方统一提交）。

    返回按写入顺序（先序）创建的节点，调用方可用它把旧记录上的引用映射到新节点。
    """
    now = now_iso()
    sort_order = 1
    created: list[Node] = []
    for spec in specs:
        node = Node(
            doc_id=doc_id,
            parent_id=parent_id,
            title=(spec.title or "未命名")[:200],
            content=spec.content or None,
            anchor_type=spec.anchor_type or "virtual",
            anchor_value=spec.anchor_value or {},
            asset_id=spec.asset_id,
            level=level,
            sort_order=sort_order,
            source=source,
            created_at=now,
            updated_at=now,
        )
        db.add(node)
        db.flush()
        created.append(node)
        sort_order += 1
        if spec.children:
            created.extend(
                insert_specs(db, doc_id, spec.children, parent_id=node.id, level=level + 1, source=source)
            )
    return created
