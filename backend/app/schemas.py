"""Pydantic 请求/响应模型（与阶段 0 契约一一对应）。"""
from pydantic import BaseModel, Field


class DocumentOut(BaseModel):
    id: int
    filename: str
    doc_type: str
    file_size: int
    page_count: int | None = None
    parse_status: str
    parse_error: str | None = None
    preview_url: str | None = None
    uploaded_at: str
    node_count: int = 0


class DocList(BaseModel):
    items: list[DocumentOut] = Field(default_factory=list)
    total: int = 0


class TreeNode(BaseModel):
    id: int
    doc_id: int
    parent_id: int | None = None
    title: str
    content: str | None = None
    anchor_type: str = "virtual"
    anchor_value: dict = Field(default_factory=dict)
    asset_id: int | None = None
    level: int = 0
    sort_order: int = 0
    source: str = "rule"
    children: list["TreeNode"] = Field(default_factory=list)


class TreeOut(BaseModel):
    doc_id: int
    nodes: list[TreeNode] = Field(default_factory=list)


class AssetOut(BaseModel):
    id: int
    doc_id: int
    type: str
    url: str
    mime: str | None = None
    width: int | None = None
    height: int | None = None
    ocr_text: str | None = None
    created_at: str


class NodeUpdate(BaseModel):
    """所有字段可选；只有请求里出现的字段才会被改（parent_id: null 表示提到根级）。"""

    title: str | None = None
    content: str | None = None
    parent_id: int | None = None
    sort_order: int | None = None
    anchor_type: str | None = None
    anchor_value: dict | None = None


class NodeCreate(BaseModel):
    doc_id: int
    parent_id: int | None = None
    title: str
    content: str | None = None
    anchor_type: str | None = "virtual"
    anchor_value: dict | None = None
    asset_id: int | None = None


class ImageUploadOut(BaseModel):
    doc: DocumentOut
    asset: AssetOut
    node: TreeNode | None = None
    ocr_text: str = ""
    warnings: list[str] = Field(default_factory=list)


# ---------- 阶段 3：教材 / 生成 / 导出 / 对话 ----------


class TextbookOut(BaseModel):
    id: int
    doc_id: int | None = None
    source_node_id: int | None = None
    title: str
    template: str
    markdown: str
    created_at: str
    updated_at: str


class TextbookList(BaseModel):
    items: list[TextbookOut] = Field(default_factory=list)


class TextbookCreate(BaseModel):
    title: str
    markdown: str = ""
    doc_id: int | None = None
    source_node_id: int | None = None
    template: str = "biology"


class TextbookUpdate(BaseModel):
    title: str | None = None
    markdown: str | None = None
    template: str | None = None


class TeachingOptions(BaseModel):
    max_words: int = Field(default=2500, ge=200, le=8000)
    with_diagrams: bool = False
    grade: str = ""


class TeachingReq(BaseModel):
    source: str = "node"  # node | subtree | document | topic
    node_id: int | None = None
    doc_id: int | None = None
    topic: str | None = None
    title: str | None = None
    template: str = "biology"
    options: TeachingOptions = Field(default_factory=TeachingOptions)
    provider_id: int | None = None  # 不传 = 用默认 AI 提供商
    requirement: str | None = None  # 用户自定义要求


class TeachingOut(BaseModel):
    textbook: TextbookOut
    markdown: str
    generation_id: int | None = None


class RenderReq(BaseModel):
    markdown: str = ""
    template: str = "biology"
    title: str | None = None


class RenderOut(BaseModel):
    html: str


class ExportReq(BaseModel):
    scope: str = "textbook"  # textbook | node | document
    target_id: int
    template: str = "biology"
    format: str = "html"  # html | pdf（pdf 走浏览器打印，后端返回 501 + print_url）
    title: str | None = None


class ExportOut(BaseModel):
    export_id: int
    format: str
    url: str
    filename: str


class ChatSendReq(BaseModel):
    content: str
    session_id: int | None = None
    provider_id: int | None = None  # 不传 = 用默认 AI 提供商


class ChatMessageOut(BaseModel):
    id: int
    role: str
    content: str
    created_at: str


class ChatSessionOut(BaseModel):
    id: int
    title: str
    created_at: str
    updated_at: str


class ChatSessionList(BaseModel):
    items: list[ChatSessionOut] = Field(default_factory=list)


class ChatMessagesOut(BaseModel):
    session_id: int
    messages: list[ChatMessageOut] = Field(default_factory=list)


class ChatSendOut(BaseModel):
    session_id: int
    title: str
    user_message: ChatMessageOut
    assistant_message: ChatMessageOut


# ---------- 阶段 3.5：用户自配 AI 提供商 ----------


class ProviderOut(BaseModel):
    id: int
    name: str
    base_url: str
    model: str
    is_default: bool = False
    has_key: bool = False
    api_key_hint: str = ""  # 只回打码后的串，如 sk-…cdef，永远不回明文
    created_at: str
    updated_at: str


class ProviderList(BaseModel):
    items: list[ProviderOut] = Field(default_factory=list)
    default_id: int | None = None
    env_fallback: bool = False  # 没有数据库配置、但 .env 里填了 DEEPSEEK_API_KEY


class ProviderCreate(BaseModel):
    name: str
    base_url: str
    model: str
    api_key: str = ""
    is_default: bool = False


class ProviderUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None  # 不传或空串 = 不改 Key；要清空用 clear_key=true
    clear_key: bool = False
    is_default: bool | None = None


class ProviderTestOut(BaseModel):
    ok: bool
    message: str
    model: str | None = None
    latency_ms: int | None = None


# ---------- 阶段 4：流程图（Mermaid） ----------


class DiagramOut(BaseModel):
    id: int
    doc_id: int | None = None
    name: str = ""
    sort_order: int = 0
    node_id: int | None = None
    textbook_id: int | None = None
    diagram_type: str
    mermaid_source: str
    created_at: str
    updated_at: str


class DiagramList(BaseModel):
    items: list[DiagramOut] = Field(default_factory=list)


class DiagramCreate(BaseModel):
    doc_id: int | None = None
    name: str = ""
    node_id: int | None = None
    textbook_id: int | None = None
    diagram_type: str = "auto"
    mermaid_source: str


class DiagramUpdate(BaseModel):
    name: str | None = None
    mermaid_source: str | None = None
    diagram_type: str | None = None


class DiagramReorderReq(BaseModel):
    doc_id: int
    diagram_type: str
    ids: list[int] = Field(default_factory=list)


class MermaidReq(BaseModel):
    doc_id: int | None = None
    name: str | None = None
    node_id: int | None = None
    textbook_id: int | None = None
    source_text: str | None = None
    mermaid_type: str = "auto"  # auto | flowchart | sequence
    provider_id: int | None = None
    requirement: str | None = None  # 用户自定义要求


class MermaidOut(BaseModel):
    diagram: DiagramOut
    valid: bool
    message: str = ""


# ---------- 知识树（AI 生成的 Markdown 横向树） ----------


class KnowledgeTreeOut(BaseModel):
    id: int
    doc_id: int | None = None
    source_node_id: int | None = None
    title: str
    markdown: str
    created_at: str
    updated_at: str


class KnowledgeTreeList(BaseModel):
    items: list[KnowledgeTreeOut] = Field(default_factory=list)


class KnowledgeTreeCreate(BaseModel):
    title: str
    markdown: str = ""
    doc_id: int | None = None
    source_node_id: int | None = None


class KnowledgeTreeUpdate(BaseModel):
    title: str | None = None
    markdown: str | None = None


class GenerateKnowledgeTreeReq(BaseModel):
    source: str = "node"  # node | subtree | document | textbook | topic
    node_id: int | None = None
    doc_id: int | None = None
    textbook_id: int | None = None
    topic: str | None = None
    title: str | None = None
    provider_id: int | None = None
    requirement: str | None = None  # 用户自定义要求


class GenerateKnowledgeTreeOut(BaseModel):
    tree: KnowledgeTreeOut
    markdown: str
    generation_id: int | None = None


# ---- 知识树知识点 ↔ 原文 / 教材 对应位置 ----

class TreeLinkNodeIn(BaseModel):
    id: str
    text: str = ""


class TreeLinksReq(BaseModel):
    nodes: list[TreeLinkNodeIn] | None = None


class LinkHitOut(BaseModel):
    score: float = 0.0
    snippet: str = ""
    section: str = ""
    kind: str = ""
    # 原文命中用
    anchor_type: str = ""
    anchor_value: dict = Field(default_factory=dict)
    # 教材命中用
    match_text: str = ""
    entity_text: str = ""
    heading: str = ""
    textbook_id: int | None = None
    textbook_title: str | None = None


class NodeLinksOut(BaseModel):
    text: str = ""
    skipped: bool = False
    doc_hits: list[LinkHitOut] = Field(default_factory=list)
    textbook_hits: list[LinkHitOut] = Field(default_factory=list)


class TreeLinksOut(BaseModel):
    tree_id: int
    doc_id: int | None = None
    nodes: dict[str, NodeLinksOut] = Field(default_factory=dict)


# ---- 阶段 6：上下文 AI 问答 + 原文笔记 ----

class AskReq(BaseModel):
    question: str = ""
    context: str = ""
    provider_id: int | None = None


class AskOut(BaseModel):
    answer: str
    model: str | None = None


class NoteOut(BaseModel):
    id: int
    doc_id: int
    quote: str = ""
    content: str
    source: str = "manual"
    target_type: str = "document"
    target_id: int | None = None
    section_key: str = ""
    section_title: str = ""
    created_at: str


class NoteList(BaseModel):
    items: list[NoteOut] = Field(default_factory=list)


class NoteCreate(BaseModel):
    doc_id: int
    quote: str = ""
    content: str
    source: str = "manual"
    target_type: str = "document"
    target_id: int | None = None
    section_key: str = ""
    section_title: str = ""


class NoteUpdate(BaseModel):
    quote: str | None = None
    content: str | None = None
    section_key: str | None = None
    section_title: str | None = None


TreeNode.model_rebuild()
