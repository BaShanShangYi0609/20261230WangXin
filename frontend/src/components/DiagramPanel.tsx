import type { DragEvent as ReactDragEvent, ReactNode } from 'react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { DiagramList, DiagramOut, DocumentOut, MermaidReqBody, TreeNode } from '../api/types'
import { useAutosaveDraft } from '../hooks/useAutosaveDraft'
import { cls } from '../lib/cls'
import { loadGenRequirement, requirementPayload, saveGenRequirement } from '../lib/genReq'
import { renderMermaid } from '../lib/mermaid'
import type { InsertResult } from './AskNoteDialog'
import GenRequirementDialog from './GenRequirementDialog'
import { useToast } from './Toast'

interface Props {
  doc: DocumentOut
  selectedNode: TreeNode | null
  /** 流程图和时序图拆成两个独立面板，各自只生成 / 展示对应类型 */
  variant: 'flowchart' | 'sequence'
  onInsertTextbook?: (quote: string, content: string) => InsertResult
  onInsertDoc?: (quote: string, content: string) => InsertResult
}

type Source = 'node' | 'textbook' | 'text'
type MType = 'flowchart' | 'sequence'

const clampZoom = (z: number) => Math.min(4, Math.max(0.25, Math.round(z * 100) / 100))

function trim(s: string, n: number): string {
  return s.length > n ? `${s.slice(0, n)}…` : s
}

// 「上一次看的图」按 文档 id + 图种类 记在浏览器 localStorage 里（内容本身还在服务端 diagrams 表）
const LAST_KEY_PREFIX = 'wl:lastDiagram:'

function readLastDiagramId(docId: number, variant: MType): number | null {
  try {
    const raw = window.localStorage.getItem(`${LAST_KEY_PREFIX}${docId}:${variant}`)
    const n = raw ? Number(raw) : NaN
    return Number.isFinite(n) && n > 0 ? n : null
  } catch {
    return null
  }
}

function writeLastDiagramId(docId: number, variant: MType, id: number | null): void {
  try {
    const key = `${LAST_KEY_PREFIX}${docId}:${variant}`
    if (id == null) window.localStorage.removeItem(key)
    else window.localStorage.setItem(key, String(id))
  } catch {
    // 无痕模式等 localStorage 不可用时忽略，不影响功能
  }
}

// 图面板：variant='flowchart' 流程图 / 'sequence' 时序图；默认只看渲染好的图（整屏宽、可缩放），点「编辑源码」进编辑器
export default function DiagramPanel({ doc, selectedNode, variant }: Props) {
  const qc = useQueryClient()
  const toast = useToast()
  const isSeq = variant === 'sequence'
  const chartLabel = isSeq ? '时序图' : '流程图'

  const providersQ = useQuery({ queryKey: ['ai-providers'], queryFn: api.listProviders })
  const providers = providersQ.data?.items ?? []
  const [providerId, setProviderId] = useState<number | null>(null)
  const effectiveProviderId = providerId ?? providersQ.data?.default_id ?? null
  const activeProvider = providers.find((p) => p.id === effectiveProviderId)

  const textbooksQ = useQuery({ queryKey: ['textbooks', doc.id], queryFn: () => api.listTextbooks(doc.id) })
  const textbooks = textbooksQ.data?.items ?? []
  const [textbookId, setTextbookId] = useState<number | null>(null)
  const effectiveTextbookId = textbookId ?? textbooks[0]?.id ?? null

  const [source, setSource] = useState<Source>('node')
  const [text, setText] = useState('')
  const [generating, setGenerating] = useState(false)

  const [diagram, setDiagram] = useState<DiagramOut | null>(null)
  const [code, setCode] = useState('')
  const [notice, setNotice] = useState('')
  const diagramRef = useRef(diagram)
  diagramRef.current = diagram
  const {
    dirty,
    saving,
    savedAt,
    markEdited,
    reset: resetDraft,
    save,
  } = useAutosaveDraft<string>({
    id: diagram?.id ?? null,
    value: code,
    equals: (a, b) => a === b,
    canSave: (value) => value.trim().length > 0,
    persist: async (id, snapshot) => {
      const sourceText = snapshot.trim()
      if (!sourceText) throw new Error('Mermaid 源码不能为空')
      const updated =
        id != null
          ? await api.updateDiagram(id, { mermaid_source: sourceText })
          : await api.createDiagram({
              mermaid_source: sourceText,
              node_id: source === 'node' && selectedNode ? selectedNode.id : null,
              textbook_id: source === 'textbook' && effectiveTextbookId ? effectiveTextbookId : null,
            })
      setDiagram(updated)
      void qc.invalidateQueries({ queryKey: ['diagrams'] })
      return updated.id
    },
    onSaved: (opts) => {
      if (!opts.silent) toast.push('已保存', 'ok')
    },
    onError: (error) => toast.push(error instanceof Error ? error.message : '保存失败', 'err'),
  })
  const [svg, setSvg] = useState('')
  const [renderError, setRenderError] = useState('')
  const [zoom, setZoom] = useState(1)
  const [nat, setNat] = useState({ w: 600, h: 400 })
  // 'preview' = 看图（默认）；'edit' = 进编辑视图改 mermaid 源码
  const [view, setView] = useState<'preview' | 'edit'>('preview')

  // 自定义生成要求（对话框里填，存 localStorage，随请求发给后端）
  const [requirement, setRequirement] = useState(() => loadGenRequirement(doc.id, 'diagram'))
  const [reqOpen, setReqOpen] = useState(false)
  useEffect(() => {
    setRequirement(loadGenRequirement(doc.id, 'diagram'))
  }, [doc.id])

  // 右侧图层栏：列出当前资料下的全部图，再按当前面板只显示流程图或时序图。
  const savedQ = useQuery({
    queryKey: ['diagrams', doc.id],
    queryFn: () => api.listDiagrams({ docId: doc.id }),
  })
  const saved = (savedQ.data?.items ?? [])
    .filter((d) => (isSeq ? d.diagram_type === 'sequence' : d.diagram_type !== 'sequence'))
    .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.id - b.id)
  const [renamingId, setRenamingId] = useState<number | null>(null)
  const [renameText, setRenameText] = useState('')
  const [dragId, setDragId] = useState<number | null>(null)
  const [dropHint, setDropHint] = useState<{ id: number; pos: 'before' | 'after' } | null>(null)

  const scrollRef = useRef<HTMLDivElement>(null)
  const hostRef = useRef<HTMLDivElement>(null)
  const zoomRef = useRef(zoom)
  zoomRef.current = zoom

  const fitWidth = useCallback(() => {
    const c = scrollRef.current
    const w = nat.w
    if (!c || c.clientWidth < 40 || !w) return false
    setZoom(clampZoom((c.clientWidth - 28) / w))
    return true
  }, [nat.w])

  // 刷新/重新进入页面时，恢复上一次看的图（按文档 + 图种类记在 localStorage 里，记录在服务端）
  useEffect(() => {
    const savedId = readLastDiagramId(doc.id, variant)
    if (savedId == null) return
    let cancelled = false
    api
      .getDiagram(savedId)
      .then((d) => {
        if (cancelled) return
        // 记录里的图类型和当前面板对不上（比如旧数据）就不恢复
        const isSeqRow = d.diagram_type === 'sequence'
        if (isSeqRow !== isSeq) {
          writeLastDiagramId(doc.id, variant, null)
          return
        }
        setDiagram(d)
        setCode(d.mermaid_source)
        resetDraft()
        setNotice('')
        if (d.node_id != null) {
          setSource('node')
        } else if (d.textbook_id != null) {
          setSource('textbook')
          setTextbookId(d.textbook_id)
        } else {
          setSource('text')
        }
        setZoom(1)
      })
      .catch(() => {
        // 图被删了 / 换过数据库：清掉本地记录，安静回到空状态
        writeLastDiagramId(doc.id, variant, null)
      })
    return () => {
      cancelled = true
    }
    // 只在进入这个文档 / 面板时恢复一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc.id, variant])

  // 当前展示的图变了就记下来，下次刷新用它恢复
  useEffect(() => {
    if (diagram) writeLastDiagramId(doc.id, variant, diagram.id)
  }, [diagram, doc.id, variant])

  // 用户在知识树里真正换了节点时：原来展示的是别的节点的图就清掉（刷新恢复时不会触发）
  const prevNodeIdRef = useRef<number | null | undefined>(undefined)
  useEffect(() => {
    const cur = selectedNode?.id ?? null
    if (prevNodeIdRef.current === undefined) {
      prevNodeIdRef.current = cur
      return
    }
    if (prevNodeIdRef.current === cur) return
    prevNodeIdRef.current = cur
    const current = diagramRef.current
    if (!current || current.node_id == null || current.node_id === cur) return
    let cancelled = false
    void (async () => {
      try {
        // 换到别的文档节点前先把当前图的改动保存完；保存失败时保留原图和源码，避免丢失。
        await save({ silent: true })
      } catch {
        return
      }
      if (cancelled || prevNodeIdRef.current !== cur) return
      setDiagram(null)
      setCode('')
      setSvg('')
      setNotice('')
      resetDraft()
    })()
    return () => {
      cancelled = true
    }
  }, [selectedNode?.id, save, resetDraft])

  // 源码改动后 0.35 秒去渲染
  useEffect(() => {
    if (!code.trim()) {
      setSvg('')
      setRenderError('')
      return
    }
    let cancelled = false
    const timer = window.setTimeout(() => {
      renderMermaid(code, variant)
        .then((r) => {
          if (cancelled) return
          setSvg(r.svg)
          setRenderError(r.error)
        })
        .catch((e) => {
          if (!cancelled) setRenderError(e instanceof Error ? e.message : '渲染失败')
        })
    }, 350)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [code, variant])

  // SVG 更新后量一下它自己的宽高（viewBox），用来做缩放和适应宽度
  useEffect(() => {
    if (!svg) return
    const el = hostRef.current?.querySelector('svg')
    if (!el) return
    const vb = (el as SVGSVGElement).viewBox?.baseVal
    let w = vb && vb.width ? vb.width : 0
    let h = vb && vb.height ? vb.height : 0
    if (!w || !h) {
      const rect = el.getBoundingClientRect()
      w = rect.width || 600
      h = rect.height || 400
    }
    setNat({ w: Math.ceil(w), h: Math.ceil(h) })
  }, [svg])

  // 默认按 100% 展示；只有用户主动点「适应宽度」才调整缩放比例。

  // 手机双指缩放：两指距离比例 → zoom（单指仍可拖动滚动）
  useEffect(() => {
    const el = scrollRef.current
    if (!el) return
    let startDist = 0
    let startZoom = 1
    const dist = (t: TouchList) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY)
    const onStart = (e: TouchEvent) => {
      if (e.touches.length === 2) {
        startDist = dist(e.touches)
        startZoom = zoomRef.current
      }
    }
    const onMove = (e: TouchEvent) => {
      if (e.touches.length === 2 && startDist > 0) {
        e.preventDefault()
        setZoom(clampZoom((startZoom * dist(e.touches)) / startDist))
      }
    }
    const onEnd = (e: TouchEvent) => {
      if (e.touches.length < 2) startDist = 0
    }
    el.addEventListener('touchstart', onStart, { passive: true })
    el.addEventListener('touchmove', onMove, { passive: false })
    el.addEventListener('touchend', onEnd, { passive: true })
    return () => {
      el.removeEventListener('touchstart', onStart)
      el.removeEventListener('touchmove', onMove)
      el.removeEventListener('touchend', onEnd)
    }
  }, [])

  async function flushDraft(): Promise<boolean> {
    try {
      await save({ silent: true })
      return true
    } catch {
      return false
    }
  }

  async function switchDiagram(d: DiagramOut) {
    if (d.id === diagramRef.current?.id) return
    if (!(await flushDraft())) return
    loadDiagram(d)
  }

  function loadDiagram(d: DiagramOut) {
    setDiagram(d)
    setCode(d.mermaid_source)
    if (d.node_id != null) setSource('node')
    else if (d.textbook_id != null) {
      setSource('textbook')
      setTextbookId(d.textbook_id)
    } else setSource('text')
    resetDraft()
    setNotice('')
    setZoom(1)
  }

  async function handleGenerate(requirementOverride?: string) {
    if (generating) return
    const body: MermaidReqBody = {
      doc_id: doc.id,
      ...(source === 'text' ? { name: text.trim().slice(0, 24) } : {}),
      mermaid_type: variant,
      provider_id: effectiveProviderId,
      requirement: requirementPayload(requirementOverride ?? requirement),
    }
    if (source === 'node') {
      if (!selectedNode) {
        toast.push('先在左侧知识树里选一个节点，或把来源改成「手填文字」', 'err')
        return
      }
      body.node_id = selectedNode.id
    } else if (source === 'textbook') {
      if (!effectiveTextbookId) {
        toast.push('这份文档还没有相关知识点，先去「相关知识点」页生成一份，或改用「手填文字」', 'err')
        return
      }
      body.textbook_id = effectiveTextbookId
    } else {
      const t = text.trim()
      if (!t) {
        toast.push(`先在下面填一段要转成${chartLabel}的文字`, 'err')
        return
      }
      body.source_text = t
    }

    if (!(await flushDraft())) return
    setGenerating(true)
    try {
      const res = await api.generateMermaid(body)
      setDiagram(res.diagram)
      setCode(res.diagram.mermaid_source)
      resetDraft()
      setNotice(res.valid ? '' : res.message)
      setZoom(1)
      await qc.invalidateQueries({ queryKey: ['diagrams'] })
      if (res.valid) toast.push(`${chartLabel}已生成，右侧可看效果，左侧可继续改源码`, 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '生成失败', 'err')
    } finally {
      setGenerating(false)
    }
  }

  async function handleNewDiagram() {
    if (generating) return
    if (!(await flushDraft())) return
    const proposed = window.prompt(`给新的${chartLabel}起个名字`, `新${chartLabel}`)
    if (proposed === null) return
    const name = proposed.trim() || `新${chartLabel}`
    const starter = isSeq
      ? 'sequenceDiagram\n  participant U as 用户\n  participant S as 系统\n  U->>S: 提交请求\n  S-->>U: 返回结果'
      : 'flowchart TD\n  A["开始"] --> B["下一步"]'
    try {
      const created = await api.createDiagram({
        doc_id: doc.id,
        name,
        diagram_type: variant,
        mermaid_source: starter,
        node_id: source === 'node' && selectedNode ? selectedNode.id : null,
        textbook_id: source === 'textbook' && effectiveTextbookId ? effectiveTextbookId : null,
      })
      setDiagram(created)
      setCode(created.mermaid_source)
      resetDraft()
      setNotice('')
      setZoom(1)
      setView('edit')
      await qc.invalidateQueries({ queryKey: ['diagrams'] })
      toast.push(`已新建${chartLabel}「${created.name}」，可以在右侧栏继续改名`, 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : `新建${chartLabel}失败`, 'err')
    }
  }

  async function commitRename(id: number) {
    const target = saved.find((d) => d.id === id)
    const name = renameText.trim().slice(0, 120)
    setRenamingId(null)
    if (!target) return
    if (!name || name === target.name) return
    try {
      const updated = await api.updateDiagram(id, { name })
      if (diagramRef.current?.id === id) setDiagram(updated)
      await qc.invalidateQueries({ queryKey: ['diagrams'] })
      toast.push('已重命名', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '重命名失败', 'err')
    }
  }

  function startLayerDrag(e: ReactDragEvent<HTMLDivElement>, d: DiagramOut) {
    if (renamingId === d.id) {
      e.preventDefault()
      return
    }
    setDragId(d.id)
    setDropHint(null)
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', String(d.id))
  }

  function overLayer(e: ReactDragEvent<HTMLDivElement>, d: DiagramOut) {
    if (dragId == null || dragId === d.id) return
    e.preventDefault()
    e.dataTransfer.dropEffect = 'move'
    const r = e.currentTarget.getBoundingClientRect()
    const pos: 'before' | 'after' = e.clientY < r.top + r.height / 2 ? 'before' : 'after'
    if (dropHint?.id !== d.id || dropHint.pos !== pos) setDropHint({ id: d.id, pos })
  }

  async function dropLayer(e: ReactDragEvent<HTMLDivElement>, targetId: number) {
    e.preventDefault()
    const sourceId = dragId ?? Number(e.dataTransfer.getData('text/plain'))
    const hint = dropHint
    setDragId(null)
    setDropHint(null)
    if (!Number.isFinite(sourceId) || sourceId === targetId) return
    const ids = saved.map((d) => d.id)
    const from = ids.indexOf(sourceId)
    if (from < 0) return
    ids.splice(from, 1)
    let at = ids.indexOf(targetId)
    if (at < 0) return
    if (hint?.id === targetId && hint.pos === 'after') at += 1
    ids.splice(at, 0, sourceId)
    if (ids.join(',') === saved.map((d) => d.id).join(',')) return
    // 先乐观更新，拖动松手立即看到新顺序；失败再回滚到服务器顺序。
    qc.setQueryData<DiagramList>(['diagrams', doc.id], (old) =>
      old
        ? {
            items: old.items.map((d) => {
              const i = ids.indexOf(d.id)
              return i >= 0 ? { ...d, sort_order: i + 1 } : d
            }),
          }
        : old,
    )
    try {
      await api.reorderDiagrams({ doc_id: doc.id, diagram_type: variant, ids })
      await qc.invalidateQueries({ queryKey: ['diagrams', doc.id] })
    } catch (err) {
      await qc.invalidateQueries({ queryKey: ['diagrams', doc.id] })
      toast.push(err instanceof Error ? err.message : '调整图层顺序失败', 'err')
    }
  }

  async function handleDelete() {
    if (!diagram) return
    if (!window.confirm(`删除这张${chartLabel}（#${diagram.id}）？`)) return
    if (!(await flushDraft())) return
    try {
      await api.deleteDiagram(diagram.id)
      writeLastDiagramId(doc.id, variant, null)
      setDiagram(null)
      setCode('')
      setSvg('')
      setNotice('')
      resetDraft()
      await qc.invalidateQueries({ queryKey: ['diagrams'] })
      toast.push('已删除', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '删除失败', 'err')
    }
  }

  const statusText = generating ? '' : saving ? '保存中…' : dirty ? '有改动未保存' : savedAt ? `已保存 ${savedAt}` : ''

  return (
    <div className="flex h-full min-h-0 flex-col bg-neutral-950/80 text-neutral-100">
      {/* 工具栏 */}
      <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-neutral-800 bg-neutral-900/60 px-2 py-2 md:px-3">
        <select
          value={source}
          onChange={(e) => setSource(e.target.value as Source)}
          disabled={generating}
          className="h-8 max-w-[52vw] truncate rounded-md border border-neutral-700 bg-neutral-900 px-2 text-xs text-neutral-200 outline-none focus:border-brand-400/60 md:max-w-[240px]"
          title={`${chartLabel}内容来源`}
        >
          <option value="node">来源：当前节点{selectedNode ? `（${trim(selectedNode.title, 12)}）` : '（未选中）'}</option>
          <option value="textbook">来源：相关知识点</option>
          <option value="text">来源：手填文字</option>
        </select>

        {source === 'textbook' && textbooks.length > 0 && (
          <select
            value={effectiveTextbookId ?? ''}
            onChange={(e) => setTextbookId(Number(e.target.value))}
            disabled={generating}
            title="选择用哪份相关知识点"
            className="h-8 max-w-[40vw] truncate rounded-md border border-neutral-700 bg-neutral-900 px-2 text-xs text-neutral-200 outline-none md:max-w-[200px]"
          >
            {textbooks.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title}
              </option>
            ))}
          </select>
        )}

        {providers.length > 0 && (
          <select
            value={effectiveProviderId ?? ''}
            onChange={(e) => setProviderId(e.target.value ? Number(e.target.value) : null)}
            disabled={generating}
            title="用哪个 AI"
            className="h-8 max-w-[42vw] truncate rounded-md border border-neutral-700 bg-neutral-900 px-2 text-xs text-neutral-200 outline-none md:max-w-[200px]"
          >
            {providers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} · {p.model}
              </option>
            ))}
          </select>
        )}

        <Btn tone="primary" onClick={() => void handleGenerate()} disabled={generating}>
          {generating ? '生成中…' : diagram ? '重新生成' : `生成${chartLabel}`}
        </Btn>
        <Btn onClick={() => void handleNewDiagram()} disabled={generating}>新建</Btn>
        <Btn onClick={() => setReqOpen(true)}>自定义要求{requirement.trim() ? ' ✓' : ''}</Btn>
        <Btn onClick={() => setView((v) => (v === 'edit' ? 'preview' : 'edit'))} tone={view === 'edit' ? 'primary' : 'default'}>
          {view === 'edit' ? '完成' : '编辑源码'}
        </Btn>

        {saved.length > 0 && (
          <select
            value={diagram && saved.some((s) => s.id === diagram.id) ? diagram.id : ''}
            onChange={(e) => {
              const d = saved.find((s) => s.id === Number(e.target.value))
              if (d) void switchDiagram(d)
            }}
            title={`切换已保存的${chartLabel}`}
            className="h-8 max-w-[36vw] truncate rounded-md border border-neutral-700 bg-neutral-900 px-2 text-xs text-neutral-300 outline-none md:hidden"
          >
            <option value="" disabled>
              选择{chartLabel}（{saved.length}）
            </option>
            {saved.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name || `${d.diagram_type === 'sequence' ? '时序图' : '流程图'} #${d.id}`}
              </option>
            ))}
          </select>
        )}

        {dirty && (
          <Btn onClick={() => void save().catch(() => undefined)} disabled={saving}>
            保存
          </Btn>
        )}
        {diagram && (
          <Btn tone="danger" onClick={() => void handleDelete()}>
            删除
          </Btn>
        )}
        {statusText && <span className="ml-auto text-[11px] text-neutral-500">{statusText}</span>}
      </div>

      {/* 手填文字输入 */}
      {source === 'text' && (
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={3}
          disabled={generating}
          placeholder={
            isSeq
              ? '把要画成时序图的交互过程贴在下面，例如：用户打开页面，前端请求后端接口，后端查询数据库并返回，前端渲染结果……'
              : '把要转成流程图的步骤/内容贴在这里，例如：用户提交订单 → 系统校验库存 → 库存充足则扣减库存并通知发货；库存不足则提示缺货……'
          }
          className="shrink-0 resize-y border-b border-neutral-800 bg-neutral-950 px-3 py-2 text-[13px] leading-relaxed text-neutral-100 outline-none placeholder:text-neutral-600 disabled:opacity-60"
        />
      )}

      {notice && (
        <div className="shrink-0 border-b border-brand-500/20 bg-brand-500/10 px-3 py-2 text-xs leading-relaxed text-brand-200">
          {notice}
        </div>
      )}

      {generating && (
        <div className="shrink-0 animate-pulse border-b border-neutral-800 bg-neutral-900/40 px-3 py-2 text-xs text-brand-300/90">
          正在让 {activeProvider ? `${activeProvider.name}（${activeProvider.model}）` : 'AI'} 生成 mermaid 源码（通常 5~40 秒，请不要关页面）…
        </div>
      )}

      {/* 图预览（默认整屏宽；进编辑视图时只隐藏不卸载，回来直接看到最新渲染）与编辑视图 */}
      <div className="flex min-h-0 flex-1">
      <div className="min-h-0 min-w-0 flex-1">
        <div className={cls('flex h-full min-h-0 flex-col', view === 'edit' && 'hidden')}>
          <div className="flex h-9 shrink-0 items-center gap-1 border-b border-neutral-800 bg-neutral-900/50 px-2 text-xs">
            <ZoomBtn onClick={() => setZoom((z) => clampZoom(z / 1.25))} title="缩小">
              −
            </ZoomBtn>
            <span className="w-12 text-center tabular-nums text-neutral-400">{Math.round(zoom * 100)}%</span>
            <ZoomBtn onClick={() => setZoom((z) => clampZoom(z * 1.25))} title="放大">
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
            <span className="ml-auto hidden text-[11px] text-neutral-600 md:inline">
              手机上可双指缩放{diagram ? ` · 图 #${diagram.id}` : ''}
            </span>
          </div>
          <div
            ref={scrollRef}
            className={cls('flex min-h-0 flex-1 overflow-auto', isSeq ? 'bg-[#fbf4fa]' : 'bg-[#f2f7fc]')}
          >
            {svg ? (
              // m-auto：缩小后内容在画布中居中；放大超出画布时自动退回左上角正常滚动。
              <div className="diagram-canvas relative m-auto shrink-0 p-3" style={{ width: nat.w * zoom + 24, height: nat.h * zoom + 24 }}>
                <div
                  ref={hostRef}
                  className="mermaid-host absolute"
                  style={{
                    left: 12,
                    top: 12,
                    width: nat.w,
                    height: nat.h,
                    transform: `scale(${zoom})`,
                    transformOrigin: 'top left',
                    background: '#ffffff',
                    borderRadius: 8,
                    padding: 4,
                    boxShadow: '0 1px 4px rgba(0,0,0,0.12)',
                  }}
                  dangerouslySetInnerHTML={{ __html: svg }}
                />
              </div>
            ) : (
              <div className="flex h-full w-full items-center justify-center px-6 text-center text-sm text-neutral-500">
                {renderError ? (
                  <div className="max-w-md rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-left">
                    <div className="text-sm font-semibold text-rose-800">{chartLabel}渲染失败</div>
                    <div className="mt-1 break-words text-xs leading-relaxed text-rose-900">{renderError}</div>
                    <div className="mt-1.5 text-[11px] text-rose-700">
                      点上方「编辑源码」检查语法（第一行要写 {isSeq ? 'sequenceDiagram' : 'flowchart TD'}），改完点「完成」再回来。
                    </div>
                  </div>
                ) : (
                  `这里显示渲染后的${chartLabel}：选好来源点上方「生成${chartLabel}」；也可以点「编辑源码」自己写 Mermaid（第一行写 ${isSeq ? 'sequenceDiagram' : 'flowchart TD'}）`
                )}
              </div>
            )}
          </div>
        </div>

        {/* 编辑视图：源码整屏宽，自动保存 */}
        {view === 'edit' && (
          <div className="flex h-full min-h-0 flex-col">
            <div className="flex h-9 shrink-0 items-center justify-between gap-2 border-b border-neutral-800 bg-neutral-900/50 px-3 text-[11px] text-neutral-500">
              <span>编辑 Mermaid 源码 · 停笔 0.9 秒自动保存，生成结果请人工校对</span>
              <button
                type="button"
                onClick={() => setView('preview')}
                className="rounded px-2 py-0.5 text-[11px] text-brand-200 transition-colors hover:bg-neutral-800"
              >
                完成，回到图预览
              </button>
            </div>
            {renderError && (
              <div className="shrink-0 border-b border-rose-400/50 bg-rose-600/30 px-3 py-2 text-xs font-medium leading-relaxed text-rose-50">
                语法有误：{renderError}（改好后点「完成」回预览看效果）
              </div>
            )}
            <textarea
              value={code}
              onChange={(e) => {
                setCode(e.target.value)
                markEdited()
              }}
              spellCheck={false}
              placeholder={
                isSeq
                  ? 'sequenceDiagram\n  participant U as 用户\n  participant S as 系统\n  U->>S: 提交请求\n  S-->>U: 返回结果'
                  : 'flowchart TD\n  A["收到订单"] --> B["校验库存"]\n  B --> C["确认发货"]'
              }
              className="min-h-0 flex-1 resize-none bg-neutral-950 px-4 py-3 font-mono text-[13px] leading-6 text-neutral-100 outline-none placeholder:text-neutral-600"
            />
          </div>
        )}
      </div>
      {/* 图层栏：像绘画软件一样按资料列出同类型的全部图，可切换、重命名、新建。 */}
      <aside className="hidden w-48 shrink-0 flex-col border-l border-neutral-800 bg-neutral-900/60 md:flex">
        <div className="flex shrink-0 items-center justify-between border-b border-neutral-800 px-2.5 py-2">
          <span className="text-xs font-medium text-neutral-300">图层 · {chartLabel}</span>
          <button
            type="button"
            onClick={() => void handleNewDiagram()}
            disabled={generating}
            className="rounded bg-action-500 px-1.5 py-0.5 text-[11px] font-medium text-on-action hover:bg-action-400 disabled:opacity-50"
          >
            ＋ 新建
          </button>
        </div>
        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto p-1.5">
          {saved.length === 0 && (
            <div className="rounded-lg border border-dashed border-neutral-700 px-2 py-4 text-center text-[11px] leading-5 text-neutral-500">
              还没有{chartLabel}
              <br />
              点上方「新建」或生成一张
            </div>
          )}
          {saved.map((d) => {
            const active = diagram?.id === d.id
            return (
              <div
                key={d.id}
                draggable={renamingId !== d.id}
                onDragStart={(e) => startLayerDrag(e, d)}
                onDragOver={(e) => overLayer(e, d)}
                onDrop={(e) => void dropLayer(e, d.id)}
                onDragEnd={() => {
                  setDragId(null)
                  setDropHint(null)
                }}
                className={cls(
                  'group relative flex items-center gap-1 rounded-lg border px-1.5 py-1.5 transition-colors',
                  active
                    ? 'border-brand-400/70 bg-brand-500/15'
                    : 'border-transparent hover:border-neutral-700 hover:bg-neutral-800/70',
                  dragId === d.id && 'opacity-40',
                )}
              >
                {dropHint?.id === d.id && dragId !== d.id && (
                  <span
                    aria-hidden="true"
                    className={cls(
                      'pointer-events-none absolute inset-x-1 z-10 h-[3px] rounded-full bg-brand-400',
                      dropHint.pos === 'before' ? '-top-[3px]' : '-bottom-[3px]',
                    )}
                  />
                )}
                <span
                  aria-hidden="true"
                  title="按住拖动调整上下顺序"
                  className="shrink-0 cursor-grab select-none px-0.5 text-[12px] leading-none text-neutral-500 opacity-70 group-hover:opacity-100 active:cursor-grabbing"
                >
                  ⋮⋮
                </span>
                {renamingId === d.id ? (
                  <input
                    autoFocus
                    value={renameText}
                    onChange={(e) => setRenameText(e.target.value)}
                    onBlur={() => void commitRename(d.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                        e.preventDefault()
                        void commitRename(d.id)
                      } else if (e.key === 'Escape') {
                        setRenamingId(null)
                      }
                    }}
                    aria-label="图名称"
                    maxLength={120}
                    className="h-7 min-w-0 flex-1 rounded border border-brand-400/60 bg-neutral-950 px-1.5 text-xs text-neutral-100 outline-none"
                  />
                ) : (
                  <button
                    type="button"
                    onClick={() => void switchDiagram(d)}
                    onDoubleClick={() => {
                      setRenameText(d.name || `${chartLabel} ${d.id}`)
                      setRenamingId(d.id)
                    }}
                    title={d.name ? `${d.name}（双击重命名）` : `未命名${chartLabel} #${d.id}（双击重命名）`}
                    className="flex min-w-0 flex-1 items-center gap-1.5 py-0.5 text-left text-xs"
                  >
                    <span className={cls('h-2 w-2 shrink-0 rounded-full', active ? 'bg-brand-400' : 'bg-neutral-600')} />
                    <span className={cls('min-w-0 flex-1 truncate', active ? 'font-medium text-brand-200' : 'text-neutral-300')}>
                      {d.name || `未命名${chartLabel} #${d.id}`}
                    </span>
                  </button>
                )}
                {renamingId !== d.id && (
                  <button
                    type="button"
                    onClick={() => {
                      setRenameText(d.name || '')
                      setRenamingId(d.id)
                    }}
                    title="重命名这张图"
                    aria-label="重命名这张图"
                    className="shrink-0 rounded px-1 text-[11px] text-neutral-500 hover:bg-neutral-800 hover:text-brand-200"
                  >
                    ✎
                  </button>
                )}
              </div>
            )
          })}
        </div>
      </aside>
      </div>

      <GenRequirementDialog
        open={reqOpen}
        kind="diagram"
        codeDoc={doc.doc_type === 'code'}
        value={requirement}
        submitLabel="保存并生成"
        onClose={() => setReqOpen(false)}
        onSave={(v) => {
          setRequirement(v)
          saveGenRequirement(doc.id, 'diagram', v)
          setReqOpen(false)
          toast.push(v.trim() ? `已按自定义要求生成${chartLabel}` : `已恢复默认要求，开始生成${chartLabel}`, 'ok')
          void handleGenerate(v)
        }}
      />

    </div>
  )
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
