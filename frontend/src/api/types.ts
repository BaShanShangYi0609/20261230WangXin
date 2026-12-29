// 与后端 schemas.py 一一对应的类型
export type DocType = 'docx' | 'pptx' | 'pdf' | 'image' | 'code'

export interface DocumentOut {
  id: number
  filename: string
  doc_type: DocType
  file_size: number
  page_count: number | null
  parse_status: string
  parse_error: string | null
  preview_url: string | null
  uploaded_at: string
  node_count: number
}

export interface DocList {
  items: DocumentOut[]
  total: number
}

export interface AnchorValue {
  para_index?: number | null
  char_start?: number
  char_end?: number
  block_idx?: number
  quote?: string
  slide_index?: number
  shape_index?: number
  bbox?: number[] | null
  page?: number
  asset_id?: number
  file_idx?: number
  file?: string
  start_line?: number
  end_line?: number
}

export interface TreeNode {
  id: number
  doc_id: number
  parent_id: number | null
  title: string
  content: string | null
  anchor_type: string
  anchor_value: AnchorValue
  asset_id: number | null
  level: number
  sort_order: number
  source: string
  children: TreeNode[]
}

export interface TreeOut {
  doc_id: number
  nodes: TreeNode[]
}

export interface PublicConfig {
  max_upload_mb: number
  allowed_ext: string[]
  llm_configured: boolean
  ocr_engine: string
  deepseek_model: string
}

// 节点类型小徽标（列表里显示一个汉字，不用图标字体）
export const ANCHOR_BADGE: Record<string, string> = {
  docx_para: '段',
  pptx_shape: '页',
  pdf_bbox: '页',
  image_bbox: '图',
  code_block: '码',
  virtual: '记',
}

export const DOC_TYPE_LABEL: Record<DocType, string> = {
  docx: 'Word',
  pptx: 'PPT',
  pdf: 'PDF',
  image: '图片',
  code: '代码',
}

// ---------- 阶段 3：相关知识点 / 生成 / 导出 / 对话 ----------

export interface TextbookOut {
  id: number
  doc_id: number | null
  source_node_id: number | null
  title: string
  template: string
  markdown: string
  created_at: string
  updated_at: string
}

export interface TextbookList {
  items: TextbookOut[]
}

export interface TeachingOut {
  textbook: TextbookOut
  markdown: string
  generation_id: number | null
}

export interface TeachingReqBody {
  source: 'node' | 'subtree' | 'document' | 'topic'
  node_id?: number | null
  doc_id?: number | null
  topic?: string | null
  title?: string | null
  template?: string
  options?: { max_words?: number; with_diagrams?: boolean }
  provider_id?: number | null
  /** 用户自定义要求（对话框里填的额外说明） */
  requirement?: string | null
}

export interface RenderOut {
  html: string
}

export interface ExportOut {
  export_id: number
  format: string
  url: string
  filename: string
}

export interface ChatMessageOut {
  id: number
  role: 'user' | 'assistant'
  content: string
  created_at: string
}

export interface ChatSessionOut {
  id: number
  title: string
  created_at: string
  updated_at: string
}

export interface ChatSessionList {
  items: ChatSessionOut[]
}

export interface ChatMessagesOut {
  session_id: number
  messages: ChatMessageOut[]
}

export interface ChatSendOut {
  session_id: number
  title: string
  user_message: ChatMessageOut
  assistant_message: ChatMessageOut
}

// ---------- 阶段 3.5：用户自配 AI 提供商 ----------

export interface ProviderOut {
  id: number
  name: string
  base_url: string
  model: string
  is_default: boolean
  has_key: boolean
  api_key_hint: string
  created_at: string
  updated_at: string
}

export interface ProviderList {
  items: ProviderOut[]
  default_id: number | null
  env_fallback: boolean
}

export interface ProviderCreateBody {
  name: string
  base_url: string
  model: string
  api_key?: string
  is_default?: boolean
}

export interface ProviderUpdateBody {
  name?: string
  base_url?: string
  model?: string
  api_key?: string
  clear_key?: boolean
  is_default?: boolean
}

export interface ProviderTestOut {
  ok: boolean
  message: string
  model: string | null
  latency_ms: number | null
}

// ---------- 阶段 4：流程图（Mermaid） ----------

export interface DiagramOut {
  id: number
  doc_id: number | null
  name: string
  sort_order: number
  node_id: number | null
  textbook_id: number | null
  diagram_type: string
  mermaid_source: string
  created_at: string
  updated_at: string
}

export interface DiagramList {
  items: DiagramOut[]
}

export interface MermaidReqBody {
  doc_id?: number | null
  name?: string | null
  node_id?: number | null
  textbook_id?: number | null
  source_text?: string | null
  mermaid_type?: 'auto' | 'flowchart' | 'sequence'
  provider_id?: number | null
  requirement?: string | null
}

export interface MermaidOut {
  diagram: DiagramOut
  valid: boolean
  message: string
}

// ---------- 知识树（AI 生成的 Markdown 横向树） ----------

export interface KnowledgeTreeOut {
  id: number
  doc_id: number | null
  source_node_id: number | null
  title: string
  markdown: string
  created_at: string
  updated_at: string
}

export interface KnowledgeTreeList {
  items: KnowledgeTreeOut[]
}

export interface GenerateTreeReqBody {
  source: 'node' | 'subtree' | 'document' | 'textbook' | 'topic'
  node_id?: number | null
  doc_id?: number | null
  textbook_id?: number | null
  topic?: string | null
  title?: string | null
  provider_id?: number | null
  requirement?: string | null
}

export interface GenerateTreeOut {
  tree: KnowledgeTreeOut
  markdown: string
  generation_id: number | null
}

// 知识树知识点 ↔ 原文 / 相关知识点 对应位置
export interface DocLinkHit {
  score: number
  snippet: string
  section: string
  kind: string
  anchor_type: string
  anchor_value: AnchorValue
}

export interface TextbookLinkHit {
  score: number
  snippet: string
  section: string
  kind: string
  match_text: string
  entity_text: string
  heading: string
  textbook_id: number
  textbook_title: string
}

export interface NodeLinks {
  text: string
  skipped: boolean
  doc_hits: DocLinkHit[]
  textbook_hits: TextbookLinkHit[]
}

export interface TreeLinksOut {
  tree_id: number
  doc_id: number | null
  nodes: Record<string, NodeLinks>
}

export interface TreeLinksReqBody {
  nodes?: { id: string; text: string }[]
}

// ---------- 阶段 6：上下文问答 + 原文笔记 ----------

export interface AskReqBody {
  question: string
  context?: string
  provider_id?: number | null
}

export interface AskOut {
  answer: string
  model?: string | null
}

export type NoteTargetType = 'document' | 'textbook' | 'tree' | 'diagram'

export interface NoteOut {
  id: number
  doc_id: number
  quote: string
  content: string
  source: string
  target_type: NoteTargetType
  target_id: number | null
  section_key: string
  section_title: string
  created_at: string
}

export interface NoteList {
  items: NoteOut[]
}
