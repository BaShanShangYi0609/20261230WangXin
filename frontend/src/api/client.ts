import type {
  AskOut,
  AskReqBody,
  ChatMessagesOut,
  ChatSendOut,
  ChatSessionList,
  DiagramList,
  DiagramOut,
  DocList,
  DocumentOut,
  ExportOut,
  GenerateTreeOut,
  GenerateTreeReqBody,
  KnowledgeTreeList,
  KnowledgeTreeOut,
  MermaidOut,
  MermaidReqBody,
  NoteList,
  NoteOut,
  NoteTargetType,
  ProviderCreateBody,
  ProviderList,
  ProviderOut,
  ProviderTestOut,
  ProviderUpdateBody,
  PublicConfig,
  RenderOut,
  TeachingOut,
  TeachingReqBody,
  TextbookList,
  TextbookOut,
  TreeLinksOut,
  TreeLinksReqBody,
  TreeOut,
} from './types'

const JSON_HEADERS = { 'Content-Type': 'application/json' }

export class ApiError extends Error {
  code: string
  status: number

  constructor(code: string, message: string, status: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, init)
  } catch {
    // fetch 本身抛错一般是后端没起 / 网络断了
    throw new ApiError('NETWORK_ERROR', '连不上后端，请确认 uvicorn 正在 8010 端口运行', 0)
  }
  if (!res.ok) {
    let body: { code?: string; message?: string } | null = null
    try {
      body = await res.json()
    } catch {
      // 错误响应不是 JSON（比如代理 502），走下面的兜底文案
    }
    throw new ApiError(body?.code ?? `HTTP_${res.status}`, body?.message ?? `请求失败（HTTP ${res.status}）`, res.status)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export const api = {
  listDocuments: () => request<DocList>('/api/documents'),
  getDocument: (id: number) => request<DocumentOut>(`/api/documents/${id}`),
  getTree: (id: number) => request<TreeOut>(`/api/documents/${id}/tree`),
  deleteDocument: (id: number) => request<void>(`/api/documents/${id}`, { method: 'DELETE' }),
  config: () => request<PublicConfig>('/api/config'),
  uploadDocument: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<DocumentOut>('/api/documents/upload', { method: 'POST', body: fd })
  },
  uploadFolder: (folderName: string, items: { file: File; path: string }[]) => {
    const fd = new FormData()
    fd.append('folder_name', folderName)
    fd.append('paths', JSON.stringify(items.map((it) => it.path)))
    for (const it of items) fd.append('files', it.file, it.file.name)
    return request<DocumentOut>('/api/documents/upload-folder', { method: 'POST', body: fd })
  },

  // ---- 相关知识点 ----
  listTextbooks: (docId?: number) =>
    request<TextbookList>(`/api/textbooks${docId != null ? `?doc_id=${docId}` : ''}`),
  createTextbook: (body: { title: string; markdown?: string; doc_id?: number | null; source_node_id?: number | null; template?: string }) =>
    request<TextbookOut>('/api/textbooks', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  updateTextbook: (id: number, patch: { title?: string; markdown?: string; template?: string }) =>
    request<TextbookOut>(`/api/textbooks/${id}`, { method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(patch) }),
  deleteTextbook: (id: number) => request<void>(`/api/textbooks/${id}`, { method: 'DELETE' }),

  // ---- 生成 / 渲染 / 导出 ----
  generateTeaching: (body: TeachingReqBody) =>
    request<TeachingOut>('/api/generate/teaching', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  renderMarkdown: (markdown: string, template = 'biology', title = '相关知识点预览') =>
    request<RenderOut>('/api/render/markdown', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ markdown, template, title }),
    }),
  exportTextbook: (textbookId: number, format: 'html' | 'md' = 'html') =>
    request<ExportOut>('/api/export', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ scope: 'textbook', target_id: textbookId, format }),
    }),

  // ---- AI 提供商（自配多个 AI） ----
  listProviders: () => request<ProviderList>('/api/ai/providers'),
  createProvider: (body: ProviderCreateBody) =>
    request<ProviderOut>('/api/ai/providers', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  updateProvider: (id: number, patch: ProviderUpdateBody) =>
    request<ProviderOut>(`/api/ai/providers/${id}`, { method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(patch) }),
  deleteProvider: (id: number) => request<void>(`/api/ai/providers/${id}`, { method: 'DELETE' }),
  testProvider: (id: number) =>
    request<ProviderTestOut>(`/api/ai/providers/${id}/test`, { method: 'POST' }),

  // ---- AI 对话 ----
  chatSessions: () => request<ChatSessionList>('/api/chat/sessions'),
  chatMessages: (sessionId: number) => request<ChatMessagesOut>(`/api/chat/sessions/${sessionId}/messages`),
  sendChat: (content: string, sessionId?: number | null, providerId?: number | null) =>
    request<ChatSendOut>('/api/chat/messages', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ content, session_id: sessionId ?? null, provider_id: providerId ?? null }),
    }),
  deleteChatSession: (sessionId: number) => request<void>(`/api/chat/sessions/${sessionId}`, { method: 'DELETE' }),

  // ---- 流程图（Mermaid） ----
  generateMermaid: (body: MermaidReqBody) =>
    request<MermaidOut>('/api/generate/mermaid', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  listDiagrams: (params: { nodeId?: number; textbookId?: number; docId?: number }) => {
    const q = new URLSearchParams()
    if (params.nodeId != null) q.set('node_id', String(params.nodeId))
    if (params.textbookId != null) q.set('textbook_id', String(params.textbookId))
    if (params.docId != null) q.set('doc_id', String(params.docId))
    const qs = q.toString()
    return request<DiagramList>(`/api/diagrams${qs ? `?${qs}` : ''}`)
  },
  getDiagram: (id: number) => request<DiagramOut>(`/api/diagrams/${id}`),
  updateDiagram: (id: number, patch: { name?: string; mermaid_source?: string; diagram_type?: string }) =>
    request<DiagramOut>(`/api/diagrams/${id}`, { method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(patch) }),
  createDiagram: (body: { name?: string; doc_id?: number | null; mermaid_source: string; diagram_type?: string; node_id?: number | null; textbook_id?: number | null }) =>
    request<DiagramOut>('/api/diagrams', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  reorderDiagrams: (body: { doc_id: number; diagram_type: 'flowchart' | 'sequence'; ids: number[] }) =>
    request<DiagramList>('/api/diagrams/reorder', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  deleteDiagram: (id: number) => request<void>(`/api/diagrams/${id}`, { method: 'DELETE' }),

  // ---- 知识树（AI 生成的 Markdown 横向树） ----
  listTrees: (docId?: number) => request<KnowledgeTreeList>(`/api/trees${docId != null ? `?doc_id=${docId}` : ''}`),
  createTree: (body: { title: string; markdown?: string; doc_id?: number | null; source_node_id?: number | null }) =>
    request<KnowledgeTreeOut>('/api/trees', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  updateTree: (id: number, patch: { title?: string; markdown?: string }) =>
    request<KnowledgeTreeOut>(`/api/trees/${id}`, { method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(patch) }),
  deleteTree: (id: number) => request<void>(`/api/trees/${id}`, { method: 'DELETE' }),
  generateTree: (body: GenerateTreeReqBody) =>
    request<GenerateTreeOut>('/api/generate/tree', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  exportTree: (treeId: number, format: 'html' | 'md' = 'html') =>
    request<ExportOut>('/api/export', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ scope: 'tree', target_id: treeId, format, template: 'tree' }),
    }),
  treeLinks: (treeId: number, body: TreeLinksReqBody = {}) =>
    request<TreeLinksOut>(`/api/trees/${treeId}/links`, {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(body),
    }),

  // ---- 上下文 AI 问答 + 原文笔记 ----
  askAI: (body: AskReqBody) =>
    request<AskOut>('/api/qa/ask', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  listNotes: (docId?: number, target?: { targetType?: NoteTargetType; targetId?: number }) => {
    const q = new URLSearchParams()
    if (docId != null) q.set('doc_id', String(docId))
    if (target?.targetType) q.set('target_type', target.targetType)
    if (target?.targetId != null) q.set('target_id', String(target.targetId))
    const qs = q.toString()
    return request<NoteList>(`/api/notes${qs ? `?${qs}` : ''}`)
  },
  createNote: (body: {
    doc_id: number
    quote?: string
    content: string
    source?: 'manual' | 'ai'
    target_type?: NoteTargetType
    target_id?: number | null
    section_key?: string
    section_title?: string
  }) =>
    request<NoteOut>('/api/notes', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) }),
  updateNote: (id: number, patch: { content?: string; quote?: string; section_key?: string; section_title?: string }) =>
    request<NoteOut>(`/api/notes/${id}`, { method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(patch) }),
  deleteNote: (id: number) => request<void>(`/api/notes/${id}`, { method: 'DELETE' }),
}
