import type { ReactNode } from 'react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type {
  DocLinkHit,
  DocumentOut,
  GenerateTreeReqBody,
  KnowledgeTreeList,
  KnowledgeTreeOut,
  NodeLinks,
  NoteOut,
  TextbookLinkHit,
  TreeNode,
} from '../api/types'
import { useAutosaveDraft } from '../hooks/useAutosaveDraft'
import { cls } from '../lib/cls'
import { plainNoteText } from '../lib/noteParts'
import { loadGenRequirement, requirementPayload, saveGenRequirement } from '../lib/genReq'
import { saveBlob } from '../lib/saveFile'
import AskNoteDialog, { type InsertResult } from './AskNoteDialog'
import GenRequirementDialog from './GenRequirementDialog'
import type { JumpContext } from './JumpSidePanel'
import MindMap, { flattenTree, parseMarkdownTree } from './MindMap'
import type { MdTreeNode } from './MindMap'
import { useToast } from './Toast'

interface Props {
  doc: DocumentOut
  selectedNode: TreeNode | null
  /** 点「原文」或右侧对应列表里的某一处：由工作台在原文预览里按锚点跳转高亮 */
  onLocateDoc: (hit: DocLinkHit) => void
  /** 点「相关知识点」或右侧对应列表里的某一处：由工作台切到相关知识点页并定位高亮 */
  onLocateTextbook: (hit: TextbookLinkHit) => void
  /** 跳转时把当前知识点的全部命中交给工作台，显示右侧小侧栏 */
  onJumpContext?: (ctx: JumpContext) => void
  /** 知识树里选中知识点后「问 AI / 加笔记」插入相关知识点或原文 */
  onInsertTextbookNote?: (quote: string, content: string) => InsertResult
  onInsertDocNote?: (quote: string, content: string) => InsertResult
}

type Scope = 'node' | 'subtree' | 'document' | 'topic'

const clampZoom = (z: number) => Math.min(2.5, Math.max(0.3, Math.round(z * 100) / 100))

// 知识树面板：AI 按「顶级知识架构师」提示词生成深度知识树（Markdown），
// 预览是思维导图式横向树（左根右枝），每个节点旁有「原文 / 相关知识点」按钮可直接定位。
export default function KnowledgeTreePanel({
  doc,
  selectedNode,
  onLocateDoc,
  onLocateTextbook,
  onJumpContext,
}: Props) {
  const qc = useQueryClient()
  const toast = useToast()
  const [askDialog, setAskDialog] = useState<{ mode: 'ask' | 'manual'; quote: string; seq: number; partKey?: string } | null>(null)

  function openAsk(mode: 'ask' | 'manual', quote: string, partKey?: string) {
    setAskDialog({ mode, quote, seq: Date.now(), partKey })
  }

  const listQ = useQuery({
    queryKey: ['trees', doc.id],
    queryFn: () => api.listTrees(doc.id),
  })
  const trees: KnowledgeTreeOut[] = listQ.data?.items ?? []

  const providersQ = useQuery({ queryKey: ['ai-providers'], queryFn: api.listProviders })
  const providers = providersQ.data?.items ?? []
  const [providerId, setProviderId] = useState<number | null>(null)
  const effectiveProviderId = providerId ?? providersQ.data?.default_id ?? null
  const activeProvider = providers.find((p) => p.id === effectiveProviderId)

  const [activeId, setActiveId] = useState<number | null>(null)
  const active = trees.find((t) => t.id === activeId) ?? trees[0]

  // 编辑区本地状态
  const [title, setTitle] = useState('')
  const [md, setMd] = useState('')
  const loadedRef = useRef<number | null>(null)
  const draft = useMemo(() => ({ title, md }), [title, md])
  const {
    dirty,
    saving,
    savedAt,
    markEdited,
    reset: resetDraft,
    save,
  } = useAutosaveDraft<{ title: string; md: string }>({
    id: active?.id ?? null,
    value: draft,
    equals: (a, b) => a.title === b.title && a.md === b.md,
    persist: async (id, snapshot) => {
      if (id == null) throw new Error('还没有知识树，无法保存')
      const updated = await api.updateTree(id, {
        title: snapshot.title.trim() || active?.title || '知识树',
        markdown: snapshot.md,
      })
      qc.setQueryData<KnowledgeTreeList>(['trees', doc.id], (old) =>
        old ? { items: old.items.map((t) => (t.id === updated.id ? updated : t)) } : old,
      )
      return updated.id
    },
    onSaved: (opts) => {
      if (!opts.silent) toast.push('已保存', 'ok')
    },
    onError: (error) => toast.push(error instanceof Error ? error.message : '保存失败', 'err'),
  })
  // 思维导图式预览：markdown → 树 → 渲染；可缩放
  const tree = useMemo(() => parseMarkdownTree(md), [md])
  const flatNodes = useMemo(() => flattenTree(tree), [tree])
  const noteParts = useMemo(() => flatNodes.map((n) => ({ key: n.id, title: plainNoteText(n.text) || n.id })), [flatNodes])
  const notesQ = useQuery({
    queryKey: ['notes', doc.id, 'tree', active?.id ?? null],
    queryFn: () => api.listNotes(doc.id, { targetType: 'tree', targetId: active!.id }),
    enabled: !!active,
  })
  const moduleNotes = useMemo(() => notesQ.data?.items ?? [], [notesQ.data])
  const notesByPart = useMemo(() => {
    const out: Record<string, NoteOut[]> = {}
    for (const note of moduleNotes) {
      if (!note.section_key) continue
      ;(out[note.section_key] ||= []).push(note)
    }
    return out
  }, [moduleNotes])
  const [zoom, setZoom] = useState(1)
  const scrollRef = useRef<HTMLDivElement>(null)
  const contentRef = useRef<HTMLDivElement>(null)
  const zoomRef = useRef(zoom)
  zoomRef.current = zoom

  // 适应宽度：按当前缩放后的实际宽度反推应该缩到多少
  const fitWidth = useCallback(() => {
    const c = scrollRef.current
    const el = contentRef.current
    if (!c || !el || c.clientWidth < 80) return false
    const w = el.getBoundingClientRect().width
    if (!w) return false
    const target = Math.min(1.3, Math.max(0.3, (zoomRef.current * (c.clientWidth - 40)) / w))
    setZoom(clampZoom(target))
    return true
  }, [])

  // 生成面板
  const [genOpen, setGenOpen] = useState(false)
  const [scopeChoice, setScopeChoice] = useState<Scope | null>(null)
  const defaultScope: Scope = selectedNode ? 'node' : 'document'
  const scope: Scope = scopeChoice ?? defaultScope
  const [topic, setTopic] = useState('')
  const [generating, setGenerating] = useState(false)

  // 导出中状态 + 导出菜单开合
  const [exporting, setExporting] = useState<'html' | 'md' | 'pdf' | null>(null)
  const [exportMenu, setExportMenu] = useState(false)
  // 'preview' = 看成品（默认）；'edit' = 进编辑视图改 Markdown
  const [view, setView] = useState<'preview' | 'edit'>('preview')

  // 自定义生成要求（对话框里填，存 localStorage，随请求发给后端）
  const [requirement, setRequirement] = useState(() => loadGenRequirement(doc.id, 'tree'))
  const [reqOpen, setReqOpen] = useState(false)
  useEffect(() => {
    setRequirement(loadGenRequirement(doc.id, 'tree'))
  }, [doc.id])

  // ---- 知识点 ↔ 原文 / 相关知识点 对应关系 ----
  const [selectedKId, setSelectedKId] = useState<string | null>(null)
  const [linkMd, setLinkMd] = useState('')
  // 切换知识树时清掉当前选中的知识点
  useEffect(() => {
    setSelectedKId(null)
  }, [active?.id])
  // 回到预览视图后等 250ms 再按当前 Markdown 匹配（避免边打字边发请求）
  useEffect(() => {
    if (!active || view !== 'preview') return
    const timer = window.setTimeout(() => setLinkMd(md), 250)
    return () => window.clearTimeout(timer)
  }, [md, view, active?.id])
  const linksQ = useQuery({
    queryKey: ['tree-links', active?.id ?? 0, linkMd],
    queryFn: async () => {
      const res = await api.treeLinks(active!.id, {
        nodes: flatNodes.map((n) => ({ id: n.id, text: n.text })),
      })
      return { ...res, _forMd: linkMd }
    },
    enabled: !!active && view === 'preview' && linkMd.trim().length > 0 && linkMd === md,
    staleTime: 2 * 60 * 1000,
  })
  // 只有匹配结果确实对应「当前这份树 + 当前 Markdown」才拿来用，防止切树/改字后用到旧匹配
  const linksData =
    linksQ.data && active && linksQ.data.tree_id === active.id && linksQ.data._forMd === md
      ? linksQ.data.nodes
      : undefined
  const linksLoading = !!active && view === 'preview' && (linkMd !== md || linksQ.isFetching)
  const selectedKNode = useMemo(
    () => (selectedKId ? flatNodes.find((n) => n.id === selectedKId) ?? null : null),
    [flatNodes, selectedKId],
  )
  const selectedKLink = selectedKId ? linksData?.[selectedKId] : undefined

  // 跳转前把这个知识点的全部命中告诉工作台，显示「本知识点相关位置」小侧栏
  const notifyJump = useCallback(
    (nodeId: string) => {
      const node = flatNodes.find((n) => n.id === nodeId)
      const link = linksData?.[nodeId]
      if (!node || !link) return
      onJumpContext?.({
        nodeId,
        text: node.text.replace(/\*\*/g, '').replace(/`/g, '').trim(),
        docHits: link.doc_hits || [],
        textbookHits: link.textbook_hits || [],
      })
    },
    [flatNodes, linksData, onJumpContext],
  )

  // 切换知识树时把内容装进编辑区
  useEffect(() => {
    if (!active) {
      loadedRef.current = null
      setTitle('')
      setMd('')
      resetDraft()
      return
    }
    if (loadedRef.current === active.id) return
    loadedRef.current = active.id
    setTitle(active.title)
    setMd(active.markdown)
    resetDraft()
  }, [active, resetDraft])

  // 默认按 100% 展示；只有用户主动点「适应宽度」才调整缩放比例。
  useEffect(() => {
    setZoom(1)
  }, [active?.id])

  async function flushDraft(): Promise<boolean> {
    try {
      await save({ silent: true })
      return true
    } catch {
      return false
    }
  }

  async function insertTreeNote(content: string, quote: string, partKey: string): Promise<boolean> {
    if (!active) {
      toast.push('还没有知识树，无法加入知识树笔记', 'err')
      return false
    }
    const part = noteParts.find((p) => p.key === partKey)
    try {
      await api.createNote({
        doc_id: doc.id,
        quote,
        content,
        source: 'manual',
        target_type: 'tree',
        target_id: active.id,
        section_key: partKey,
        section_title: part?.title || '',
      })
      await qc.invalidateQueries({ queryKey: ['notes', doc.id, 'tree', active.id] })
      toast.push(`已加入知识树笔记 · ${part?.title || '本部分'}`, 'ok')
      return true
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '加入知识树笔记失败', 'err')
      return false
    }
  }

  async function removeTreeNote(noteId: number) {
    if (!active) return
    if (!window.confirm('删除这条知识点笔记？')) return
    try {
      await api.deleteNote(noteId)
      await qc.invalidateQueries({ queryKey: ['notes', doc.id, 'tree', active.id] })
      toast.push('已删除笔记', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '删除笔记失败', 'err')
    }
  }

  async function switchTree(id: number) {
    if (id === active?.id) return
    if (!(await flushDraft())) return
    setActiveId(id)
  }

  async function handleGenerate() {
    if (generating) return
    const body: GenerateTreeReqBody = {
      source: scope,
      doc_id: doc.id,
      provider_id: effectiveProviderId,
      requirement: requirementPayload(requirement),
    }
    if (scope === 'node' || scope === 'subtree') {
      if (!selectedNode) {
        toast.push('先在左侧知识树里选中一个节点', 'err')
        return
      }
      body.node_id = selectedNode.id
    }
    if (scope === 'topic') {
      const t = topic.trim()
      if (!t) {
        toast.push('先在下面填一个主题，比如「项目复盘方法」', 'err')
        return
      }
      body.topic = t
    }

    if (!(await flushDraft())) return
    setGenerating(true)
    try {
      const res = await api.generateTree(body)
      loadedRef.current = res.tree.id
      setActiveId(res.tree.id)
      setTitle(res.tree.title)
      setMd(res.tree.markdown)
      resetDraft()
      setGenOpen(false)
      setView('preview')
      await qc.invalidateQueries({ queryKey: ['trees', doc.id] })
      toast.push('知识树生成完成，可以点「编辑」继续改', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '生成失败', 'err')
    } finally {
      setGenerating(false)
    }
  }

  async function handleNewBlank() {
    try {
      if (!(await flushDraft())) return
      const tree = await api.createTree({
        title: '新知识树',
        markdown:
          '# 新知识树\n\n- **核心概念**\n  - 核心本质\n    - 在这里写一句话讲清本质\n  - 底层逻辑·运作机制\n    - 机制步骤\n  - 易混淆点·认知误区\n    - 常见误解\n  - 实际应用场景\n    - 用在哪里\n',
        doc_id: doc.id,
      })
      await qc.invalidateQueries({ queryKey: ['trees', doc.id] })
      setActiveId(tree.id)
      setView('edit')
      toast.push('已新建空白知识树，写好后点「完成」看树状效果', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '新建失败', 'err')
    }
  }

  async function handleDelete() {
    if (!active) return
    if (!window.confirm(`删除知识树「${active.title}」？删除后不可恢复。`)) return
    if (!(await flushDraft())) return
    try {
      await api.deleteTree(active.id)
      loadedRef.current = null
      setActiveId(null)
      resetDraft()
      await qc.invalidateQueries({ queryKey: ['trees', doc.id] })
      toast.push('已删除', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '删除失败', 'err')
    }
  }

  // 导出文件：先让后端生成并拿到下载地址，再尽量用「另存为」对话框让用户选保存位置（不支持的环境回退普通下载）
  async function handleExport(kind: 'html' | 'md') {
    if (!active || exporting) return
    setExporting(kind)
    try {
      if (dirty) await save({ silent: true })
      const out = await api.exportTree(active.id, kind)
      const res = await fetch(out.url)
      if (!res.ok) throw new Error(`取导出文件失败（HTTP ${res.status}）`)
      const blob = await res.blob()
      const mime = kind === 'html' ? 'text/html' : 'text/markdown'
      const ext = kind === 'html' ? '.html' : '.md'
      const result = await saveBlob(out.filename, blob, mime, ext, kind === 'html' ? 'HTML 网页' : 'Markdown 文档')
      if (result === 'picker') toast.push(`已保存：${out.filename}`, 'ok')
      else if (result === 'download') toast.push('已开始下载（当前环境不支持选保存位置，会存到浏览器默认下载目录）', 'ok')
      else if (result === 'failed') toast.push('保存失败，请重试', 'err')
    } catch (e) {
      if (e instanceof Error) toast.push(e.message, 'err')
    } finally {
      setExporting(null)
    }
  }

  async function handleExportPdf() {
    if (!active || exporting) return
    setExporting('pdf')
    // 先同步开一个空窗口，避免 await 之后被浏览器当成弹窗拦截
    const win = window.open('', '_blank')
    try {
      if (dirty) await save({ silent: true })
      if (win) {
        win.location.href = `/api/trees/${active.id}/print?autoprint=1`
      } else {
        toast.push('浏览器拦截了新窗口，请允许本站弹出窗口后重试', 'err')
      }
    } catch (e) {
      win?.close()
      if (e instanceof Error) toast.push(e.message, 'err')
    } finally {
      setExporting(null)
    }
  }

  const statusText = saving ? '保存中…' : dirty ? '有改动未保存' : savedAt ? `已保存 ${savedAt}` : ''

  return (
    <div className="flex h-full min-h-0 flex-col bg-neutral-950/80 text-neutral-100">
      {/* 工具栏 */}
      {active && (
        <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-neutral-800 bg-neutral-900/60 px-2 py-2 md:px-3">
          <select
            value={active.id}
            onChange={(e) => void switchTree(Number(e.target.value))}
            className="h-8 max-w-[44vw] truncate rounded-md border border-neutral-700 bg-neutral-900 px-2 text-xs text-neutral-200 outline-none focus:border-brand-400/60 md:max-w-[220px]"
            title="切换知识树"
          >
            {trees.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title}
              </option>
            ))}
          </select>
          <Btn onClick={() => setGenOpen((v) => !v)} tone="primary" disabled={generating}>
            {genOpen ? '收起生成' : '生成'}
          </Btn>
          <Btn onClick={() => void handleNewBlank()}>新建</Btn>
          <Btn
            onClick={() => setView((v) => (v === 'edit' ? 'preview' : 'edit'))}
            tone={view === 'edit' ? 'primary' : 'default'}
          >
            {view === 'edit' ? '完成' : '编辑'}
          </Btn>
          <Btn onClick={() => void save().catch(() => undefined)} disabled={!dirty || saving}>
            保存
          </Btn>
          <Btn onClick={() => setReqOpen(true)}>自定义要求{requirement.trim() ? ' ✓' : ''}</Btn>
          <Btn
            onClick={() =>
              openAsk('manual', '', selectedKId ?? noteParts.find((p) => p.key !== 'n0')?.key ?? noteParts[0]?.key)
            }
          >
            加笔记
          </Btn>
          <div className="relative">
            <Btn onClick={() => setExportMenu((v) => !v)} disabled={exporting !== null}>
              {exporting ? '导出中…' : '导出 ▾'}
            </Btn>
            {exportMenu && (
              <>
                <div className="fixed inset-0 z-30" onClick={() => setExportMenu(false)} />
                <div className="absolute left-0 top-full z-40 mt-1 w-64 overflow-hidden rounded-lg border border-neutral-700 bg-neutral-900 py-1 shadow-2xl shadow-black/50">
                  <MenuItem
                    onClick={() => {
                      setExportMenu(false)
                      void handleExport('html')
                    }}
                  >
                    <div>保存为 HTML 文件（.html）</div>
                    <div className="text-[11px] text-neutral-500">带树状排版样式，双击就能看</div>
                  </MenuItem>
                  <MenuItem
                    onClick={() => {
                      setExportMenu(false)
                      void handleExport('md')
                    }}
                  >
                    <div>保存为 Markdown 文件（.md）</div>
                    <div className="text-[11px] text-neutral-500">纯文本列表，方便导入其他笔记工具</div>
                  </MenuItem>
                  <MenuItem
                    onClick={() => {
                      setExportMenu(false)
                      void handleExportPdf()
                    }}
                  >
                    <div>另存为 PDF（浏览器打印）</div>
                    <div className="text-[11px] text-neutral-500">新窗口弹出打印框，目标选「另存为 PDF」</div>
                  </MenuItem>
                </div>
              </>
            )}
          </div>
          <Btn onClick={() => void handleDelete()} tone="danger">
            删除
          </Btn>
          {statusText && <span className="ml-auto text-[11px] text-neutral-500">{statusText}</span>}
        </div>
      )}

      {/* 生成面板 */}
      {(genOpen || (!active && !listQ.isLoading)) && (
        <div className="shrink-0 border-b border-neutral-800 bg-neutral-900/40 px-3 py-3">
          {!active && (
            <div className="mb-2 text-sm text-neutral-300">
              还没有知识树。选一个范围，让 AI 以「顶级知识架构师」视角写一份深度知识树（横向树 + 核心本质 / 易混淆点 / 底层逻辑 / 应用场景）。
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-neutral-500">生成范围</label>
            <select
              value={scope}
              onChange={(e) => setScopeChoice(e.target.value as Scope)}
              disabled={generating}
              className="h-8 rounded-md border border-neutral-700 bg-neutral-900 px-2 text-xs text-neutral-200 outline-none focus:border-brand-400/60"
            >
              <option value="node" disabled={!selectedNode}>
                当前选中节点{selectedNode ? `：${trim(selectedNode.title, 16)}` : '（先在左边点一个节点）'}
              </option>
              <option value="subtree" disabled={!selectedNode}>
                当前节点及子节点
              </option>
              <option value="document">整份文档</option>
              <option value="topic">自定义主题</option>
            </select>
            {providers.length > 0 && (
              <>
                <label className="text-xs text-neutral-500">用哪个 AI</label>
                <select
                  value={effectiveProviderId ?? ''}
                  onChange={(e) => setProviderId(e.target.value ? Number(e.target.value) : null)}
                  disabled={generating}
                  title="选择生成用的 AI"
                  className="h-8 max-w-[48vw] truncate rounded-md border border-neutral-700 bg-neutral-900 px-2 text-xs text-neutral-200 outline-none focus:border-brand-400/60 md:max-w-[220px]"
                >
                  {providers.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} · {p.model}
                    </option>
                  ))}
                </select>
              </>
            )}
            <Btn onClick={() => void handleGenerate()} tone="primary" disabled={generating}>
              {generating ? '生成中…' : active ? '开始生成（会新建一份知识树）' : '开始生成'}
            </Btn>
          </div>
          {scope === 'topic' && (
            <input
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              disabled={generating}
        placeholder="主题，比如：项目复盘方法；也可以点右下角「AI 细化问题」先把主题写详细"
              className="mt-2 h-9 w-full rounded-md border border-neutral-700 bg-neutral-950 px-2.5 text-[13px] text-neutral-100 outline-none placeholder:text-neutral-600 focus:border-brand-400/60"
            />
          )}
          {generating && (
            <div className="mt-2 animate-pulse text-xs text-brand-300/90">
              正在调用 {activeProvider ? `${activeProvider.name}（${activeProvider.model}）` : 'AI'} 生成知识树（通常 30~120 秒，请不要关页面）…
            </div>
          )}
          {!generating && (
            <div className="mt-1.5 text-[11px] text-neutral-600">
              固定要求：3~4 级横向无序列表（核心概念 → 主要维度 → 关键细节 → 延伸/应用），精炼关键词，
              必含「核心本质 / 易混淆点·认知误区 / 底层逻辑·运作机制 / 实际应用场景」，重点加粗。
            </div>
          )}
        </div>
      )}

      {listQ.isLoading && <div className="p-6 text-center text-sm text-neutral-500">加载中…</div>}

      {listQ.error && (
        <div className="p-4 text-sm text-rose-300">
          {listQ.error instanceof Error ? listQ.error.message : '加载知识树失败'}
        </div>
      )}

      {/* 成品预览：横向思维导图式树（默认整屏，编辑时只隐藏不卸载，点「完成」回来就是最新的） */}
      {active && (
        <div className="min-h-0 flex-1">
          <div className={cls('flex h-full min-h-0 flex-col', view === 'edit' && 'hidden')}>
            {/* 缩放条 */}
            <div className="flex h-9 shrink-0 items-center gap-1 border-b border-neutral-800 bg-neutral-900/50 px-2 text-xs">
              <ZoomBtn onClick={() => setZoom((z) => clampZoom(z / 1.2))} title="缩小">
                −
              </ZoomBtn>
              <span className="w-12 text-center tabular-nums text-neutral-400">{Math.round(zoom * 100)}%</span>
              <ZoomBtn onClick={() => setZoom((z) => clampZoom(z * 1.2))} title="放大">
                ＋
              </ZoomBtn>
              <ZoomBtn
                onClick={() => {
                  fitWidth()
                }}
              >
                适应宽度
              </ZoomBtn>
              <ZoomBtn
                onClick={() => {
                  setZoom(1)
                }}
              >
                100%
              </ZoomBtn>
              <span className="ml-auto hidden truncate pl-2 text-[11px] text-neutral-600 md:inline">
                点节点看原文 / 相关知识点对应位置，节点旁按钮直接跳转
              </span>
            </div>
            {/* 纯白画布直接铺满；选中知识点时右侧（手机浮层）列出它在原文 / 相关知识点里的对应位置 */}
            <div className="relative flex min-h-0 flex-1">
              <div ref={scrollRef} className="flex min-h-0 min-w-0 flex-1 overflow-auto bg-white p-4 md:p-6">
                {/* m-auto：缩放后内容比视口小时水平、垂直居中；比视口大时自动退回左上角正常滚动。 */}
                <div ref={contentRef} style={{ zoom }} className="mm-tree m-auto shrink-0">
                  <MindMap
                    root={tree}
                    links={linksData}
                    linksLoading={linksLoading}
                    selectedId={selectedKId}
                    onSelect={(n) => setSelectedKId(n.id)}
                    notesByPart={notesByPart}
                    onAddNote={(node) => openAsk('manual', plainNoteText(node.text), node.id)}
                    onDeleteNote={(id) => void removeTreeNote(id)}
                    onLocateDoc={(node, hit) => {
                      notifyJump(node.id)
                      onLocateDoc(hit)
                    }}
                    onLocateTextbook={(node, hit) => {
                      notifyJump(node.id)
                      onLocateTextbook(hit)
                    }}
                  />
                </div>
              </div>
              {selectedKNode && (
                <LinksPanel
                  node={selectedKNode}
                  link={selectedKLink}
                  loading={linksLoading}
                  error={linksQ.isError}
                  onClose={() => setSelectedKId(null)}
                  onAsk={(mode) => {
                    const plain = selectedKNode.text.replace(/\*\*/g, '').replace(/`/g, '').trim()
                    openAsk(mode, plain, selectedKNode.id)
                  }}
                  canNote
                  onLocateDoc={(hit) => {
                    if (selectedKId) notifyJump(selectedKId)
                    onLocateDoc(hit)
                  }}
                  onLocateTextbook={(hit) => {
                    if (selectedKId) notifyJump(selectedKId)
                    onLocateTextbook(hit)
                  }}
                />
              )}
            </div>
          </div>

          {/* 编辑视图：标题 + Markdown 全文，整屏宽 */}
          {view === 'edit' && (
            <div className="flex h-full min-h-0 flex-col">
              <div className="flex h-9 shrink-0 items-center justify-between gap-2 border-b border-neutral-800 bg-neutral-900/50 px-3 text-[11px] text-neutral-500">
                <span>编辑知识树 Markdown · 停笔 0.9 秒自动保存；用两个空格缩进表示下一级</span>
                <button
                  type="button"
                  onClick={() => setView('preview')}
                  className="rounded px-2 py-0.5 text-[11px] text-brand-200 transition-colors hover:bg-neutral-800"
                >
                  完成，回到知识树
                </button>
              </div>
              <input
                value={title}
                onChange={(e) => {
                  setTitle(e.target.value)
                  markEdited()
                }}
                placeholder="知识树标题"
                className="h-11 w-full shrink-0 border-b border-neutral-800 bg-neutral-950 px-4 text-[15px] font-medium text-neutral-100 outline-none placeholder:text-neutral-600"
              />
              <textarea
                value={md}
                onChange={(e) => {
                  setMd(e.target.value)
                  markEdited()
                }}
                spellCheck={false}
                placeholder={'# 知识树标题\n\n- **核心概念**\n  - 核心本质\n    - **一句话本质**\n  - 易混淆点·认知误区\n    - 常见误解'}
                className="min-h-0 w-full flex-1 resize-none bg-neutral-950 px-4 py-3 font-mono text-[13px] leading-6 text-neutral-100 outline-none placeholder:text-neutral-600"
              />
            </div>
          )}
        </div>
      )}

      <AskNoteDialog
        open={!!askDialog}
        mode={askDialog?.mode ?? 'manual'}
        quote={askDialog?.quote ?? ''}
        originLabel="知识树"
        parts={noteParts}
        initialPartKey={askDialog?.partKey}
        insertHereLabel="加入知识树笔记"
        onInsertHere={insertTreeNote}
        onClose={() => setAskDialog(null)}
      />

      <GenRequirementDialog
        open={reqOpen}
        kind="tree"
        codeDoc={doc.doc_type === 'code'}
        value={requirement}
        onClose={() => setReqOpen(false)}
        onSave={(v) => {
          setRequirement(v)
          saveGenRequirement(doc.id, 'tree', v)
          toast.push(v ? '已保存自定义知识树要求' : '已恢复默认知识树要求', 'ok')
        }}
      />
    </div>
  )
}

function LinksPanel({
  node,
  link,
  loading,
  error,
  onClose,
  onAsk,
  canNote,
  onLocateDoc,
  onLocateTextbook,
}: {
  node: MdTreeNode
  link?: NodeLinks
  loading: boolean
  error?: boolean
  onClose: () => void
  onAsk: (mode: 'ask' | 'manual') => void
  canNote: boolean
  onLocateDoc: (hit: DocLinkHit) => void
  onLocateTextbook: (hit: TextbookLinkHit) => void
}) {
  const plain = node.text.replace(/\*\*/g, '').replace(/`/g, '').trim()
  const docHits = link && !link.skipped ? link.doc_hits : []
  const tbHits = link && !link.skipped ? link.textbook_hits : []
  return (
    <aside className="absolute inset-y-0 right-0 z-20 flex w-[88vw] max-w-[350px] flex-col border-l border-neutral-800 bg-neutral-950 shadow-2xl shadow-black/60 md:static md:z-auto md:w-[320px] md:max-w-none md:shadow-none">
      <div className="shrink-0 border-b border-neutral-800 bg-neutral-900/70 px-3 py-2">
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <div className="text-[11px] text-neutral-500">知识点对应位置</div>
            <div className="mt-0.5 break-words text-[13px] font-medium leading-5 text-brand-100">{plain || '（空节点）'}</div>
          </div>
          <button
            type="button"
            onClick={onClose}
            title="关闭"
            className="shrink-0 rounded px-1.5 py-0.5 text-base leading-none text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
          >
            ×
          </button>
        </div>
        {canNote && plain && (
          <div className="mt-2 flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => onAsk('ask')}
              className="rounded-md bg-action-500 px-2 py-1 text-[11px] font-medium text-on-action transition-colors hover:bg-action-400"
            >
              问 AI
            </button>
            <button
              type="button"
              onClick={() => onAsk('manual')}
              className="rounded-md bg-neutral-800 px-2 py-1 text-[11px] text-neutral-200 transition-colors hover:bg-neutral-700"
            >
              加笔记
            </button>
            <span className="text-[10px] text-neutral-600">可加入本知识点、相关知识点或原文</span>
          </div>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3 text-xs">
        {loading && !link ? (
          <div className="animate-pulse text-neutral-400">正在原文和相关知识点里匹配对应位置…</div>
        ) : error && !link ? (
          <div className="text-rose-300">匹配失败：连不上后端或接口出错，稍后再点一次这个知识点重试。</div>
        ) : link?.skipped ? (
          <div className="rounded-md border border-neutral-800 px-2.5 py-2 text-[11px] leading-5 text-neutral-400">
            这是分类标题（比如「核心本质」「底层逻辑」），不是具体知识点。点它下面的具体要点，就能看到对应的原文和相关知识点位置。
          </div>
        ) : (
          <div className="space-y-4">
            <section>
              <div className="mb-1.5 flex items-center gap-2 text-[11px] font-medium text-neutral-400">
                <span>原文位置</span>
                <span className="rounded bg-neutral-800 px-1.5 py-0.5 text-[10px] text-neutral-300">{docHits.length} 处</span>
              </div>
              {docHits.length === 0 ? (
                <div className="rounded-md border border-neutral-800 px-2.5 py-2 text-[11px] leading-5 text-neutral-500">
                  原文里没找到对应的段落（AI 可能做了概括改写，或这块内容本来就不在原文里）。
                </div>
              ) : (
                <ul className="space-y-1.5">
                  {docHits.map((h, i) => (
                    <li key={i}>
                      <button
                        type="button"
                        onClick={() => onLocateDoc(h)}
                        className="block w-full rounded-md border border-neutral-800 bg-neutral-900/60 px-2.5 py-2 text-left transition-colors hover:border-brand-400/50 hover:bg-neutral-800"
                      >
                        <div className="line-clamp-3 text-[12px] leading-5 text-neutral-200">{h.snippet || '（无文字）'}</div>
                        <div className="mt-1 flex items-center justify-between gap-2 text-[10px] text-neutral-500">
                          <span className="truncate" title={h.section || '文档正文'}>
                            {h.section || '文档正文'}
                          </span>
                          <span className="shrink-0 text-brand-300">跳转原文 →</span>
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section>
              <div className="mb-1.5 flex items-center gap-2 text-[11px] font-medium text-neutral-400">
                <span>相关知识点位置</span>
                <span className="rounded bg-neutral-800 px-1.5 py-0.5 text-[10px] text-neutral-300">{tbHits.length} 处</span>
              </div>
              {tbHits.length === 0 ? (
                <div className="rounded-md border border-neutral-800 px-2.5 py-2 text-[11px] leading-5 text-neutral-500">
                  相关知识点里没找到对应的段落（可能还没生成相关知识点，或相关知识点写法和这里不一样）。
                </div>
              ) : (
                <ul className="space-y-1.5">
                  {tbHits.map((h, i) => (
                    <li key={i}>
                      <button
                        type="button"
                        onClick={() => onLocateTextbook(h)}
                        className="block w-full rounded-md border border-neutral-800 bg-neutral-900/60 px-2.5 py-2 text-left transition-colors hover:border-brand-400/50 hover:bg-neutral-800"
                      >
                        <div className="line-clamp-3 text-[12px] leading-5 text-neutral-200">{h.snippet || '（无文字）'}</div>
                        <div className="mt-1 flex items-center justify-between gap-2 text-[10px] text-neutral-500">
                          <span className="truncate" title={`${h.textbook_title} · ${h.section || ''}`}>
                            {h.textbook_title}
                            {h.section ? ` · ${h.section}` : ''}
                          </span>
                          <span className="shrink-0 text-brand-300">跳转相关知识点 →</span>
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        )}
      </div>
    </aside>
  )
}

function trim(s: string, n: number): string {
  return s.length > n ? `${s.slice(0, n)}…` : s
}

function Btn({
  children,
  onClick,
  disabled,
  tone = 'default',
}: {
  children: ReactNode
  onClick: () => void
  disabled?: boolean
  tone?: 'default' | 'primary' | 'danger'
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cls(
        'h-8 shrink-0 rounded-md px-2.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-45',
        tone === 'primary' && 'bg-action-500 text-on-action shadow-sm ring-1 ring-black/10 hover:bg-action-400',
        tone === 'danger' && 'bg-transparent text-rose-300 ring-1 ring-rose-400/25 hover:bg-rose-500/10',
        tone === 'default' && 'bg-neutral-800 text-neutral-200 hover:bg-neutral-700',
      )}
    >
      {children}
    </button>
  )
}

function ZoomBtn({ children, onClick, title }: { children: ReactNode; onClick: () => void; title?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className="h-7 min-w-7 shrink-0 rounded px-1.5 text-xs text-neutral-300 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
    >
      {children}
    </button>
  )
}

function MenuItem({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="block w-full px-3 py-2 text-left text-xs text-neutral-200 transition-colors hover:bg-neutral-800"
    >
      {children}
    </button>
  )
}
