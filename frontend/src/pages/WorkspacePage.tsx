import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent, ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { AnchorValue, DocLinkHit, TextbookLinkHit, TreeNode } from '../api/types'
import ChatDock from '../components/ChatDock'
import DiagramPanel from '../components/DiagramPanel'
import KnowledgeTreePanel from '../components/KnowledgeTreePanel'
import JumpSidePanel from '../components/JumpSidePanel'
import type { JumpContext } from '../components/JumpSidePanel'
import PreviewPane from '../components/PreviewPane'
import TextbookPanel from '../components/TextbookPanel'
import { useToast } from '../components/Toast'
import TreePanel from '../components/TreePanel'
import { useMediaQuery } from '../hooks/useMediaQuery'
import type { AnchorTarget } from '../lib/anchor'
import { PaneScopeContext } from '../lib/paneScope'
import { cls } from '../lib/cls'

type Pane = 'tree' | 'preview' | 'knowledge' | 'textbook' | 'diagram' | 'sequence'
type MainTab = 'preview' | 'knowledge' | 'textbook' | 'diagram' | 'sequence'
const TAB_OPTIONS: { key: MainTab; label: string }[] = [
  { key: 'preview', label: '原文预览' },
  { key: 'knowledge', label: '知识树' },
  { key: 'textbook', label: '相关知识点' },
  { key: 'diagram', label: '流程图' },
  { key: 'sequence', label: '时序图' },
]

// 工作台：桌面左侧树 + 右侧「原文预览 / 知识树 / 相关知识点 / 流程图 / 时序图」；手机单栏底部 6 个 Tab；右下角 AI 细化问题
export default function WorkspacePage() {
  const params = useParams()
  const docId = Number(params.id)
  const validId = Number.isFinite(docId) && docId > 0
  const isMobile = useMediaQuery('(max-width: 767px)')
  const toast = useToast()
  const qc = useQueryClient()
  const navigate = useNavigate()

  const docQ = useQuery({
    queryKey: ['doc', docId],
    queryFn: () => api.getDocument(docId),
    enabled: validId,
  })
  const treeQ = useQuery({
    queryKey: ['tree', docId],
    queryFn: () => api.getTree(docId),
    enabled: validId,
  })

  const [selected, setSelected] = useState<TreeNode | null>(null)
  const [anchorSeq, setAnchorSeq] = useState(0)
  // 手机端当前面板；桌面端侧栏常驻，只用 tab 控制右侧显示预览/相关知识点/流程图
  const [pane, setPane] = useState<Pane>('tree')
  const [tab, setTab] = useState<MainTab>('preview')
  // 向右拆分：左右两个工作区各自选一个模块，中间分隔条可拖动调节宽度。
  const [split, setSplit] = useState(false)
  const [rightTab, setRightTab] = useState<MainTab>('textbook')
  const [splitPct, setSplitPct] = useState(50)
  const splitDragRef = useRef<{ pointerId: number } | null>(null)
  const splitActive = !isMobile && split
  // 从 AI 对话「用作相关知识点主题」带过来的文本
  const [topicSeed, setTopicSeed] = useState<{ text: string; n: number } | null>(null)
  // 从知识树节点 / 对应列表点「原文」：直接按匹配到的块锚点定位（不依赖文档树节点那么粗）
  const [docLocate, setDocLocate] = useState<{
    anchorType: string
    anchorValue: AnchorValue
    seq: number
    label: string
  } | null>(null)
  // 从知识树节点 / 对应列表点「相关知识点」：带上命中段落文字/章节，交给相关知识点面板定位高亮
  const [tbLocate, setTbLocate] = useState<{
    seq: number
    textbook_id?: number
    entity_text?: string
    match_text?: string
    heading?: string
    section?: string
    snippet?: string
  } | null>(null)
  const [deletingDoc, setDeletingDoc] = useState(false)
  // 跳转时的小侧栏：当前知识点在原文 / 相关知识点里的全部命中
  const [jumpCtx, setJumpCtx] = useState<JumpContext | null>(null)
  // 原文加/删笔记后 +1，让预览 iframe 重新加载带笔记的 preview.html
  const [previewRev, setPreviewRev] = useState(0)
  // 其它面板发起「插入相关知识点笔记」的请求，交给相关知识点面板写进 Markdown
  const [noteSeed, setNoteSeed] = useState<{ seq: number; quote: string; content: string } | null>(null)
  const noteSeqRef = useRef(0)
  const noteResolversRef = useRef(new Map<number, (ok: boolean) => void>())
  const resolveNoteSeed = useCallback((seq: number, ok: boolean) => {
    const resolve = noteResolversRef.current.get(seq)
    if (!resolve) return
    noteResolversRef.current.delete(seq)
    resolve(ok)
  }, [])
  useEffect(() => {
    const resolvers = noteResolversRef.current
    return () => {
      for (const resolve of resolvers.values()) resolve(false)
      resolvers.clear()
    }
  }, [])

  // 把笔记作为原文笔记保存到后端（存 notes 表，预览时注入显示）
  const insertDocNote = useCallback(
    async (
      quote: string,
      content: string,
      section?: { key?: string; title?: string },
    ) => {
      try {
        const sectionTitle = section?.title || ''
        await api.createNote({
          doc_id: docId,
          // 没选中具体文字时用部分标题做锚点，让笔记落在该部分里而不是一律堆到文末。
          quote: quote || sectionTitle,
          content,
          source: 'manual',
          target_type: 'document',
          target_id: docId,
          section_key: section?.key || '',
          section_title: sectionTitle,
        })
        await qc.invalidateQueries({ queryKey: ['doc-notes', docId] })
        setPreviewRev((r) => r + 1)
        toast.push('已插入原文笔记', 'ok')
      } catch (e) {
        // 由提问弹窗统一提示错误；这里抛出以保持弹窗打开、保留刚写的内容。
        throw e
      }
    },
    [docId, qc, toast],
  )
  // 把笔记插入当前相关知识点（相关知识点面板持续挂载，会接收 noteSeed 并自动保存）。
  // 等相关知识点面板报告是否真正写入成功，弹窗才知道能不能关闭，失败时不会丢内容。
  const insertTextbookNote = useCallback((quote: string, content: string): Promise<boolean> => {
    const seq = ++noteSeqRef.current
    return new Promise<boolean>((resolve) => {
      noteResolversRef.current.set(seq, resolve)
      setNoteSeed({ seq, quote, content })
      window.setTimeout(() => resolveNoteSeed(seq, false), 4000)
    })
  }, [resolveNoteSeed])

  // 拍平文档知识树，供「知识树节点 → 原文定位」按关键词匹配
  const flatNodes = useMemo(() => {
    const out: TreeNode[] = []
    const walk = (list: TreeNode[]) => {
      for (const n of list) {
        out.push(n)
        if (n.children.length) walk(n.children)
      }
    }
    if (treeQ.data) walk(treeQ.data.nodes)
    return out
  }, [treeQ.data])
  // 原文笔记的「所属部分」：文档知识树的章节 / 节点。
  const docNoteParts = useMemo(
    () => flatNodes.map((n) => ({ key: `node:${n.id}`, title: n.title })),
    [flatNodes],
  )

  // 「原文」定位：按后端匹配到的锚点（docx 段落 / pdf 页内框 / pptx 形状 / 图片框）直接跳转高亮
  const locateInDoc = useCallback(
    (hit: DocLinkHit, side: 'left' | 'right' = 'left') => {
      const bIdx = hit.anchor_value?.block_idx
      if (typeof bIdx === 'number') {
        // 原文知识树里刚好有锚在这块的节点就顺便选中，左侧目录跟着定位
        const node = flatNodes.find(
          (n) => n.anchor_type === hit.anchor_type && n.anchor_value?.block_idx === bIdx,
        )
        if (node) setSelected(node)
      }
      setDocLocate({
        anchorType: hit.anchor_type,
        anchorValue: hit.anchor_value || {},
        seq: Date.now(),
        label: hit.snippet || hit.section || '原文位置',
      })
      if (isMobile) setPane('preview')
      else if (side === 'right') setRightTab('preview')
      else setTab('preview')
    },
    [flatNodes, isMobile],
  )

  // 「相关知识点」定位：切到对应相关知识点页，由相关知识点面板在预览里找到命中段落并滚动高亮
  const locateInTextbook = useCallback(
    (hit: TextbookLinkHit, side: 'left' | 'right' = 'left') => {
      setTbLocate({
        seq: Date.now(),
        textbook_id: hit.textbook_id,
        entity_text: hit.entity_text,
        match_text: hit.match_text,
        heading: hit.heading,
        section: hit.section,
        snippet: hit.snippet,
      })
      if (isMobile) setPane('textbook')
      else if (side === 'right') setRightTab('textbook')
      else setTab('textbook')
    },
    [isMobile],
  )

  function handleSelect(node: TreeNode) {
    // 手动点文档节点后，以节点的锚点为准（清掉知识树带来的临时定位）
    setDocLocate(null)
    setJumpCtx(null)
    setSelected(node)
    setAnchorSeq((s) => s + 1)
    if (isMobile) setPane('preview')
  }

  const handleLocate = useCallback(
    (ok: boolean, reason?: string) => {
      if (!ok && reason) toast.push(reason, 'err')
    },
    [toast],
  )

  const handleUseTopic = useCallback(
    (text: string) => {
      setTopicSeed({ text, n: Date.now() })
      if (isMobile) setPane('textbook')
      else setTab('textbook')
    },
    [isMobile],
  )

  async function handleDeleteDoc() {
    if (!docQ.data || deletingDoc) return
    if (
      !window.confirm(
        `删除「${docQ.data.filename}」？\n文档、节点、原文笔记、知识树和导出缓存会一起删除，原文件副本也会删除。此操作不可恢复。`,
      )
    ) {
      return
    }
    setDeletingDoc(true)
    try {
      await api.deleteDocument(docId)
      toast.push('已删除资料', 'ok')
      qc.removeQueries({ queryKey: ['doc', docId] })
      qc.removeQueries({ queryKey: ['tree', docId] })
      await qc.invalidateQueries({ queryKey: ['documents'] })
      navigate('/', { replace: true })
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '删除资料失败', 'err')
      setDeletingDoc(false)
    }
  }

  function selectLeft(next: MainTab) {
    if (splitActive && next === rightTab) setRightTab(tab)
    setTab(next)
  }

  function selectRight(next: MainTab) {
    if (next === tab) setTab(rightTab)
    setRightTab(next)
  }

  function startSplitDrag(e: ReactPointerEvent<HTMLDivElement>) {
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    splitDragRef.current = { pointerId: e.pointerId }
  }

  function moveSplitDrag(e: ReactPointerEvent<HTMLDivElement>) {
    if (splitDragRef.current?.pointerId !== e.pointerId) return
    const host = e.currentTarget.parentElement
    if (!host) return
    const r = host.getBoundingClientRect()
    setSplitPct(Math.min(75, Math.max(25, Math.round(((e.clientX - r.left) / Math.max(1, r.width)) * 100))))
  }

  function endSplitDrag(e: ReactPointerEvent<HTMLDivElement>) {
    if (splitDragRef.current?.pointerId !== e.pointerId) return
    splitDragRef.current = null
    try {
      e.currentTarget.releasePointerCapture(e.pointerId)
    } catch {
      // 指针已释放
    }
  }

  function renderPanelByKey(which: MainTab, side: 'left' | 'right' = 'left') {
    if (!docQ.data) return <div className="p-6 text-center text-sm text-neutral-500">加载中…</div>
    if (which === 'preview') {
      return (
        <PreviewPane
          docId={docId}
          previewUrl={previewUrl}
          title={docLocate ? `当前定位：${docLocate.label}` : selected ? `当前定位：${selected.title}` : docQ.data.filename}
          anchor={anchor}
          anchorSeq={activeAnchorSeq}
          onLocate={handleLocate}
          onInsertDocNote={insertDocNote}
          onInsertTextbookNote={insertTextbookNote}
          onNotesChanged={() => setPreviewRev((r) => r + 1)}
          noteParts={docNoteParts}
          activeNotePartKey={selected ? `node:${selected.id}` : undefined}
        />
      )
    }
    if (which === 'knowledge') {
      return (
        <KnowledgeTreePanel
          doc={docQ.data}
          selectedNode={selected}
          onLocateDoc={(hit) => locateInDoc(hit, side)}
          onLocateTextbook={(hit) => locateInTextbook(hit, side)}
          onJumpContext={(ctx) => setJumpCtx(ctx)}
          onInsertTextbookNote={insertTextbookNote}
          onInsertDocNote={insertDocNote}
        />
      )
    }
    if (which === 'textbook') {
      return (
        <TextbookPanel
          doc={docQ.data}
          selectedNode={selected}
          topicSeed={topicSeed}
          locateSeed={tbLocate}
          noteSeed={noteSeed}
          onNoteSeedHandled={resolveNoteSeed}
          onInsertDocNote={insertDocNote}
        />
      )
    }
    return (
      <DiagramPanel
        doc={docQ.data}
        selectedNode={selected}
        variant={which === 'sequence' ? 'sequence' : 'flowchart'}
        onInsertTextbook={insertTextbookNote}
        onInsertDoc={insertDocNote}
      />
    )
  }

  // 知识树匹配到的原文位置优先；否则用左侧选中的文档节点
  const anchor: AnchorTarget | null = docLocate
    ? { anchorType: docLocate.anchorType, anchorValue: docLocate.anchorValue }
    : selected
      ? { anchorType: selected.anchor_type, anchorValue: selected.anchor_value ?? {} }
      : null
  const activeAnchorSeq = docLocate ? docLocate.seq : anchorSeq
  // 预览地址带上版本号：原文笔记增删后 +1，让 iframe 重新加载带笔记的 preview.html
  const previewUrl = docQ.data?.preview_url ? `${docQ.data.preview_url}?v=${previewRev}` : null

  if (!validId) {
    return <CenteredHint text="文档编号不合法" />
  }

  if (docQ.error) {
    return (
      <CenteredHint
        text={docQ.error instanceof Error ? docQ.error.message : '加载文档失败'}
        action={
          <Link to="/" className="mt-3 text-sm text-brand-300 underline-offset-4 hover:underline">
            返回资料库
          </Link>
        }
      />
    )
  }

  return (
    <div className="flex h-full flex-col bg-neutral-950/80 text-neutral-100">
      {/* 顶栏 */}
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-neutral-800 px-2 md:px-3">
        <Link
          to="/"
          className="shrink-0 rounded-md px-2 py-1 text-sm text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
        >
          ← 资料库
        </Link>
        <div className="min-w-0 flex-1 truncate text-center text-sm font-medium text-neutral-200">
          {docQ.data?.filename ?? '加载中…'}
        </div>
        <button
          type="button"
          onClick={() => void handleDeleteDoc()}
          disabled={deletingDoc || !docQ.data}
          className="shrink-0 rounded-md px-2 py-1 text-xs font-medium text-rose-300 ring-1 ring-rose-400/30 transition-colors hover:bg-rose-500/15 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-50"
          title="删除当前资料"
        >
          {deletingDoc ? '删除中…' : '删除资料'}
        </button>
        <div className="hidden w-14 shrink-0 text-right text-xs text-neutral-500 sm:block">
          {docQ.data ? `${docQ.data.node_count} 节点` : ''}
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        {/* 手机端：目录占满整屏，靠底部 Tab 切换；桌面端目录收进原文预览面板里（见下方 sidebar） */}
        {isMobile && (
          <aside
            className={cls(
              'flex min-h-0 min-w-0 flex-1 flex-col bg-neutral-900/40',
              pane !== 'tree' && 'hidden',
            )}
          >
            <TreePanel
              nodes={treeQ.data?.nodes ?? []}
              selectedId={selected?.id ?? null}
              onSelect={handleSelect}
              loading={treeQ.isLoading}
            />
          </aside>
        )}

        {/* 右侧工作区：手机端整屏单栏，桌面端 = 顶部 Tab + 预览/相关知识点 */}
        <main
          className={cls(
            'relative flex min-h-0 min-w-0 flex-1 flex-col',
            isMobile && pane === 'tree' && 'hidden',
          )}
          style={splitActive ? { paddingRight: `${100 - splitPct}%` } : undefined}
        >
          {!isMobile && (
            <div className="flex h-10 shrink-0 items-center gap-1 overflow-x-auto border-b border-neutral-800 bg-neutral-900 px-2">
              {TAB_OPTIONS.map((o) => (
                <TabBtn key={o.key} active={tab === o.key} onClick={() => selectLeft(o.key)}>
                  {o.label}
                </TabBtn>
              ))}
              <button
                type="button"
                onClick={() => {
                  if (splitActive) {
                    setSplit(false)
                  } else {
                    const other = TAB_OPTIONS.find((o) => o.key !== tab)
                    if (other) setRightTab(other.key)
                    setSplit(true)
                  }
                }}
                title={splitActive ? '关闭右侧拆分' : '向右拆分：左右并列看两个模块，可拖动中间分隔条'}
                className={cls(
                  'ml-auto h-7 shrink-0 rounded-md border px-2 text-[11px] font-medium transition-colors',
                  splitActive
                    ? 'border-brand-400 bg-brand-500/20 text-brand-200'
                    : 'border-neutral-700 text-neutral-300 hover:border-brand-400/70 hover:text-brand-200',
                )}
              >
                {splitActive ? '▥ 取消拆分' : '▥ 向右拆分'}
              </button>
            </div>
          )}

          {!splitActive && (<>
          {/* 预览：手机端不卸载，只隐藏，避免 iframe 反复重载 */}
          <div className={cls('min-h-0 flex-1', mobileHidden(isMobile, pane, tab, 'preview') && 'hidden')}>
            <PreviewPane
              docId={docId}
              previewUrl={previewUrl}
              title={
                docLocate
                  ? `当前定位：${docLocate.label}`
                  : selected
                    ? `当前定位：${selected.title}`
                    : docQ.data?.filename
              }
              anchor={anchor}
              anchorSeq={activeAnchorSeq}
              onLocate={handleLocate}
              onInsertDocNote={insertDocNote}
              onInsertTextbookNote={insertTextbookNote}
              onNotesChanged={() => setPreviewRev((r) => r + 1)}
              noteParts={docNoteParts}
              activeNotePartKey={selected ? `node:${selected.id}` : undefined}
              sidebar={
                !isMobile && !splitActive ? (
                  <TreePanel
                    nodes={treeQ.data?.nodes ?? []}
                    selectedId={selected?.id ?? null}
                    onSelect={handleSelect}
                    loading={treeQ.isLoading}
                  />
                ) : undefined
              }
            />
          </div>

          {/* 知识树：AI 生成的深度知识树（Markdown 横向树），常驻挂载 */}
          <div className={cls('min-h-0 flex-1', mobileHidden(isMobile, pane, tab, 'knowledge') && 'hidden')}>
            {docQ.data ? (
              <KnowledgeTreePanel
                doc={docQ.data}
                selectedNode={selected}
                onLocateDoc={locateInDoc}
                onLocateTextbook={locateInTextbook}
                onJumpContext={(ctx) => setJumpCtx(ctx)}
                onInsertTextbookNote={insertTextbookNote}
                onInsertDocNote={insertDocNote}
              />
            ) : (
              <div className="p-6 text-center text-sm text-neutral-500">加载中…</div>
            )}
          </div>

          {/* 相关知识点：同样常驻挂载，切回时编辑状态不丢 */}
          <div className={cls('min-h-0 flex-1', mobileHidden(isMobile, pane, tab, 'textbook') && 'hidden')}>
            {docQ.data ? (
              <TextbookPanel
                doc={docQ.data}
                selectedNode={selected}
                topicSeed={topicSeed}
                locateSeed={tbLocate}
                noteSeed={noteSeed}
                onNoteSeedHandled={resolveNoteSeed}
                onInsertDocNote={insertDocNote}
              />
            ) : (
              <div className="p-6 text-center text-sm text-neutral-500">加载中…</div>
            )}
          </div>

          {/* 流程图 / 时序图：拆成两个独立面板，各自只生成/展示对应类型，风格也不同 */}
          <div className={cls('min-h-0 flex-1', mobileHidden(isMobile, pane, tab, 'diagram') && 'hidden')}>
            {docQ.data ? (
              <DiagramPanel
                doc={docQ.data}
                selectedNode={selected}
                variant="flowchart"
                onInsertTextbook={insertTextbookNote}
                onInsertDoc={insertDocNote}
              />
            ) : (
              <div className="p-6 text-center text-sm text-neutral-500">加载中…</div>
            )}
          </div>
          <div className={cls('min-h-0 flex-1', mobileHidden(isMobile, pane, tab, 'sequence') && 'hidden')}>
            {docQ.data ? (
              <DiagramPanel
                doc={docQ.data}
                selectedNode={selected}
                variant="sequence"
                onInsertTextbook={insertTextbookNote}
                onInsertDoc={insertDocNote}
              />
            ) : (
              <div className="p-6 text-center text-sm text-neutral-500">加载中…</div>
            )}
          </div>
          </>)}

          {splitActive && (
            <div className="split-pane relative min-h-0 min-w-0 flex-1 overflow-hidden">
              <PaneScopeContext.Provider value={true}>{renderPanelByKey(tab, 'left')}</PaneScopeContext.Provider>
            </div>
          )}

          {splitActive && (
            <>
              <div
                role="separator"
                aria-orientation="vertical"
                aria-label="拖动调整左右区域宽度"
                onPointerDown={startSplitDrag}
                onPointerMove={moveSplitDrag}
                onPointerUp={endSplitDrag}
                onPointerCancel={endSplitDrag}
                title="拖动调整左右宽度"
                className="absolute inset-y-0 z-30 w-2.5 cursor-col-resize touch-none bg-transparent hover:bg-brand-400/30"
                style={{ left: `calc(${splitPct}% - 5px)` }}
              >
                <div className="pointer-events-none absolute inset-y-0 left-1/2 w-[3px] -translate-x-1/2 bg-neutral-600" />
              </div>
              <section
                className="split-pane absolute inset-y-0 right-0 z-20 flex min-w-0 flex-col border-l-2 border-brand-400/50 bg-neutral-950"
                style={{ left: `${splitPct}%` }}
                aria-label="拆分出的右侧工作区"
              >
                <div className="flex h-10 shrink-0 items-center gap-1 overflow-x-auto border-b border-neutral-800 bg-neutral-900 px-2">
                  {TAB_OPTIONS.map((o) => (
                    <TabBtn key={o.key} active={rightTab === o.key} onClick={() => selectRight(o.key)}>
                      {o.label}
                    </TabBtn>
                  ))}
                  <span className="ml-auto shrink-0 rounded bg-brand-500/15 px-1.5 py-0.5 text-[10px] text-brand-200">右屏</span>
                </div>
                <div className="min-h-0 flex-1 overflow-hidden">
                  <PaneScopeContext.Provider value={true}>{renderPanelByKey(rightTab, 'right')}</PaneScopeContext.Provider>
                </div>
              </section>
            </>
          )}

          {/* 跳转时的小侧栏：列出当前知识点全部原文 / 相关知识点命中（预览和相关知识点页都显示） */}
          {jumpCtx &&
            (isMobile ? pane === 'preview' || pane === 'textbook' : tab === 'preview' || tab === 'textbook') && (
              <JumpSidePanel
                ctx={jumpCtx}
                onLocateDoc={locateInDoc}
                onLocateTextbook={locateInTextbook}
                onClose={() => setJumpCtx(null)}
              />
            )}
        </main>
      </div>

      {/* 手机端底部 Tab */}
      {isMobile && (
        <nav className="grid h-14 shrink-0 grid-cols-6 border-t border-neutral-800 bg-neutral-900">
          <TabButton active={pane === 'tree'} onClick={() => setPane('tree')}>
            目录
          </TabButton>
          <TabButton active={pane === 'preview'} onClick={() => setPane('preview')}>
            预览
          </TabButton>
          <TabButton active={pane === 'knowledge'} onClick={() => setPane('knowledge')}>
            知识树
          </TabButton>
          <TabButton active={pane === 'textbook'} onClick={() => setPane('textbook')}>
            相关知识点
          </TabButton>
          <TabButton active={pane === 'diagram'} onClick={() => setPane('diagram')}>
            流程图
          </TabButton>
          <TabButton active={pane === 'sequence'} onClick={() => setPane('sequence')}>
            时序图
          </TabButton>
        </nav>
      )}

      {/* 右下角 AI 细化问题悬浮框（AI 回答可插入笔记） */}
      <ChatDock
        onUseAsTopic={handleUseTopic}
        onInsertTextbook={insertTextbookNote}
        onInsertDoc={insertDocNote}
      />

    </div>
  )
}

// 当前面板是否该被隐藏：手机端看 pane，桌面端看 tab
function mobileHidden(isMobile: boolean, pane: Pane, tab: MainTab, which: MainTab): boolean {
  return isMobile ? pane !== which : tab !== which
}

function TabButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cls(
        'flex items-center justify-center text-sm transition-colors',
        active ? 'bg-neutral-800/60 font-medium text-brand-200' : 'text-neutral-400 hover:text-neutral-200',
      )}
    >
      {children}
    </button>
  )
}

function TabBtn({ active, onClick, children }: { active: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cls(
        'h-8 rounded-md px-3 text-[13px] transition-colors',
        active ? 'bg-neutral-800 font-medium text-brand-200' : 'text-neutral-400 hover:bg-neutral-800/60 hover:text-neutral-200',
      )}
    >
      {children}
    </button>
  )
}

function CenteredHint({ text, action }: { text: string; action?: ReactNode }) {
  return (
    <div className="flex h-full flex-col items-center justify-center bg-neutral-950/80 px-4 text-center text-sm text-neutral-400">
      <div>{text}</div>
      {action}
    </div>
  )
}
