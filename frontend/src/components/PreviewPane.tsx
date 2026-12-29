import { cloneElement, isValidElement, useCallback, useEffect, useRef, useState } from 'react'
import type { ReactElement, ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { NoteOut } from '../api/types'
import type { AnchorTarget } from '../lib/anchor'
import { clearHighlights, locateAnchor } from '../lib/anchor'
import { applyReaderZoom, useAppearance } from '../lib/appearance'
import { cls } from '../lib/cls'
import type { NotePart } from '../lib/noteParts'
import AskNoteDialog, { type InsertResult } from './AskNoteDialog'
import { useToast } from './Toast'

interface Props {
  docId: number
  previewUrl: string | null
  title?: string
  anchor: AnchorTarget | null
  /** 每点一次节点就 +1，同一个节点重复点也能重新高亮 */
  anchorSeq: number
  onLocate?: (ok: boolean, reason?: string) => void
  /** 预览区左侧的目录侧栏（由父组件传入，与相关知识点的「章节定位」侧栏同层级） */
  sidebar?: ReactNode
  /** 划词问 AI 后选择「插入原文笔记」→ 交给工作台存到 /api/notes */
  onInsertDocNote?: (quote: string, content: string, section?: { key?: string; title?: string }) => InsertResult
  /** 划词问 AI 后选择「插入相关知识点笔记」→ 交给工作台插入相关知识点 Markdown */
  onInsertTextbookNote?: (quote: string, content: string) => InsertResult
  /** 笔记增删后工作台刷新预览（重新拉取 preview.html） */
  onNotesChanged?: () => void
  /** 原文笔记可归属的部分（来自文档知识树） */
  noteParts?: NotePart[]
  activeNotePartKey?: string
}

// 预览区：同源 iframe 加载后端生成的 preview.html，直接操作 contentDocument 做滚动与高亮；
// iframe 里划词会弹出「问 AI / 加笔记」，原文笔记在服务端注入到预览 HTML 里显示
export default function PreviewPane({
  docId,
  previewUrl,
  title,
  anchor,
  anchorSeq,
  onLocate,
  sidebar,
  onInsertDocNote,
  onNotesChanged,
  noteParts,
  activeNotePartKey,
}: Props) {
  const qc = useQueryClient()
  const toast = useToast()
  const [appearance] = useAppearance()
  const iframeRef = useRef<HTMLIFrameElement>(null)
  const loadedRef = useRef(false)
  const [loading, setLoading] = useState(true)
  // 左侧目录侧栏可完全收起（收起后预览左上角出现「目录」按钮，和相关知识点的章节定位一致）
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const sidebarNode =
    sidebar && isValidElement(sidebar)
      ? cloneElement(sidebar as ReactElement<{ onCollapse?: () => void }>, {
          onCollapse: () => setSidebarOpen(false),
        })
      : sidebar

  // 划词浮条 + 问 AI 对话框 + 笔记列表
  const [selPop, setSelPop] = useState<{ text: string; x: number; y: number } | null>(null)
  const [askDialog, setAskDialog] = useState<{ mode: 'ask' | 'manual'; quote: string; seq: number } | null>(null)
  const [notesOpen, setNotesOpen] = useState(false)

  const notesQ = useQuery({
    queryKey: ['doc-notes', docId],
    queryFn: () => api.listNotes(docId, { targetType: 'document', targetId: docId }),
    enabled: docId > 0,
  })
  const notes: NoteOut[] = notesQ.data?.items ?? []

  // onLocate / anchor 存进 ref，避免父组件每次 render 新函数导致 effect 反复触发
  const onLocateRef = useRef(onLocate)
  onLocateRef.current = onLocate
  const anchorRef = useRef<AnchorTarget | null>(anchor)
  anchorRef.current = anchor

  function apply(): boolean {
    const iframe = iframeRef.current
    if (!iframe || !loadedRef.current) return false
    const doc = iframe.contentDocument
    if (!doc) return false
    const target = anchorRef.current
    if (!target) {
      clearHighlights(doc)
      return true
    }
    const res = locateAnchor(doc, target)
    onLocateRef.current?.(res.ok, res.reason)
    return res.ok
  }

  // 切换文档：iframe 会重新加载，先复位状态
  useEffect(() => {
    loadedRef.current = false
    setLoading(true)
    setSelPop(null)
  }, [previewUrl])

  // 设置栏改了预览字号后，已打开的原文预览立即随之缩放，不用重新加载。
  useEffect(() => {
    applyReaderZoom(iframeRef.current?.contentDocument, appearance.readerFontSize)
  }, [appearance.readerFontSize, previewUrl])

  // iframe 里划词：在选区下方弹「问 AI / 加笔记」
  const bindSelection = useCallback(() => {
    const iframe = iframeRef.current
    const fdoc = iframe?.contentDocument
    if (!iframe || !fdoc) return
    const onUp = () => {
      window.setTimeout(() => {
        const fwin = fdoc.defaultView
        const sel = fwin?.getSelection()
        const text = sel ? sel.toString().replace(/\s+/g, ' ').trim() : ''
        if (!text) {
          setSelPop(null)
          return
        }
        let rect: DOMRect | null = null
        try {
          if (sel && sel.rangeCount > 0) rect = sel.getRangeAt(0).getBoundingClientRect()
        } catch {
          rect = null
        }
        if (!rect) {
          setSelPop(null)
          return
        }
        const fr = iframe.getBoundingClientRect()
        const x = Math.min(Math.max(8, fr.left + rect.left + rect.width / 2 - 62), Math.max(8, window.innerWidth - 140))
        const y = Math.min(Math.max(8, fr.top + rect.bottom + 8), Math.max(8, window.innerHeight - 48))
        setSelPop({ text: text.slice(0, 1000), x, y })
      }, 10)
    }
    const hide = () => setSelPop(null)
    fdoc.addEventListener('mouseup', onUp)
    fdoc.addEventListener('mousedown', hide)
    fdoc.addEventListener('scroll', hide, true)
  }, [])

  // 点击节点 / 从知识树点「原文」后定位：iframe 可能刚从别的标签页切回可见，
  // 所以等它可见且已加载再滚，否则每 120ms 重试，最多约 1.8 秒。
  useEffect(() => {
    if (anchorSeq === 0) return
    let cancelled = false
    let tries = 0
    const timers: number[] = []
    const run = () => {
      if (cancelled) return
      const iframe = iframeRef.current
      if (!iframe) return
      const visible = iframe.clientWidth > 0 && iframe.clientHeight > 0
      if (!visible || !loadedRef.current) {
        tries += 1
        if (tries < 15) timers.push(window.setTimeout(run, 120))
        return
      }
      apply()
    }
    timers.push(window.setTimeout(run, 30))
    return () => {
      cancelled = true
      timers.forEach((t) => window.clearTimeout(t))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [anchorSeq])

  function handleLoad() {
    loadedRef.current = true
    setLoading(false)
    applyReaderZoom(iframeRef.current?.contentDocument, appearance.readerFontSize)
    bindSelection()
    apply()
  }

  function openAsk(mode: 'ask' | 'manual', quote: string) {
    setSelPop(null)
    setAskDialog({ mode, quote, seq: Date.now() })
  }

  async function removeNote(id: number) {
    if (!window.confirm('删除这条原文笔记？')) return
    try {
      await api.deleteNote(id)
      await qc.invalidateQueries({ queryKey: ['doc-notes', docId] })
      onNotesChanged?.()
      toast.push('已删除笔记', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '删除失败', 'err')
    }
  }

  return (
    <div className="relative flex h-full min-h-0 flex-col bg-neutral-900/80">
      {/* 收起目录后进入专注阅读：工具栏也隐藏，只保留浮动的「展开目录」按钮，原文铺满整块区域。 */}
      {(!sidebar || sidebarOpen || loading) && (
      <div className="flex h-9 shrink-0 items-center gap-1 border-b border-neutral-800 px-3 text-xs text-neutral-400">
        <span className="min-w-0 flex-1 truncate">{title || '预览'}</span>
        {docId > 0 && (
          <>
            <button
              type="button"
              onClick={() => openAsk('manual', '')}
              className="shrink-0 rounded px-2 py-0.5 text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
              title="自己写一条笔记附在原文里"
            >
              加笔记
            </button>
            <button
              type="button"
              onClick={() => setNotesOpen((v) => !v)}
              className={cls(
                'shrink-0 rounded px-2 py-0.5 transition-colors',
                notesOpen ? 'bg-neutral-800 text-brand-200' : 'text-neutral-400 hover:bg-neutral-800 hover:text-neutral-100',
              )}
              title="查看 / 删除原文里的笔记"
            >
              笔记 {notes.length}
            </button>
          </>
        )}
        {previewUrl && (
          <a
            href={previewUrl}
            target="_blank"
            rel="noreferrer"
            className="shrink-0 rounded px-2 py-0.5 text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
          >
            新窗口打开
          </a>
        )}
      </div>
      )}

      {/* 原文笔记列表（点「笔记 N」展开） */}
      {notesOpen && docId > 0 && (
        <div className="absolute right-2 top-10 z-30 w-[min(23rem,calc(100vw-1rem))] overflow-hidden rounded-xl border border-neutral-700 bg-neutral-900 shadow-2xl shadow-black/60">
          <div className="flex items-center justify-between border-b border-neutral-800 px-3 py-2 text-[11px] text-neutral-400">
            <span>原文笔记（{notes.length}）</span>
            <button
              type="button"
              onClick={() => setNotesOpen(false)}
              className="rounded px-1.5 text-base leading-none text-neutral-500 hover:bg-neutral-800 hover:text-neutral-200"
            >
              ×
            </button>
          </div>
          <div className="max-h-72 space-y-2 overflow-y-auto px-3 py-2">
            {notes.length === 0 ? (
              <div className="text-[11px] leading-5 text-neutral-500">
                还没有原文笔记。在原文里选中文字，点浮出来的「加笔记」或「问 AI」，也可以点上方「加笔记」直接写一条。
              </div>
            ) : (
              notes.map((n) => (
                <div key={n.id} className="rounded-lg border border-neutral-800 bg-neutral-950/60 px-2.5 py-2">
                  <div
                    className="whitespace-pre-wrap break-words text-[12px] leading-5"
                    style={{ color: 'var(--wl-note-text, #e08a8a)', fontFamily: '"KaiTi","STKaiti","Kaiti SC","FangSong",serif' }}
                  >
                    ✎ {n.content}
                  </div>
                  {n.quote && (
                    <div className="mt-1 truncate text-[10px] text-neutral-500" title={n.quote}>
                      针对：{n.quote}
                    </div>
                  )}
                  {n.section_title && (
                    <div className="mt-1 truncate text-[10px] text-neutral-500" title={n.section_title}>
                      所属部分：{n.section_title}
                    </div>
                  )}
                  <div className="mt-1 flex items-center justify-between gap-2 text-[10px] text-neutral-600">
                    <span>
                      {n.source === 'ai' ? 'AI 回答' : '手动'} ·{' '}
                      {new Date(n.created_at).toLocaleString('zh-CN', { hour12: false })}
                    </span>
                    <button
                      type="button"
                      onClick={() => void removeNote(n.id)}
                      className="rounded px-1 text-rose-400 transition-colors hover:bg-rose-500/10"
                    >
                      删除
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      <div className="flex min-h-0 flex-1">
        {sidebar && sidebarOpen && (
          <div className="flex min-h-0 w-[320px] shrink-0 flex-col border-r border-neutral-800 bg-neutral-900/40">
            {sidebarNode}
          </div>
        )}
        <div className="relative min-h-0 min-w-0 flex-1">
          {sidebar && !sidebarOpen && (
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              className="absolute left-2 top-2 z-10 rounded-md bg-neutral-900/90 px-2 py-1 text-[11px] text-neutral-200 ring-1 ring-neutral-700 transition-colors hover:bg-neutral-800"
            >
              « 展开目录
            </button>
          )}
          {previewUrl ? (
            <iframe
              key={previewUrl}
              ref={iframeRef}
              src={previewUrl}
              title="文档预览"
              onLoad={handleLoad}
              className="h-full w-full border-0 bg-[#f2f2ef]"
            />
          ) : (
            <div className="flex h-full items-center justify-center text-sm text-neutral-500">暂无预览</div>
          )}
          {loading && previewUrl && (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-neutral-900/70 text-sm text-neutral-300">
              预览加载中…
            </div>
          )}
          {/* 原文划词浮条 */}
          {selPop && (
            <div
              className="fixed z-40 flex items-center gap-1 rounded-lg border border-neutral-700 bg-neutral-900/95 px-1.5 py-1 shadow-xl shadow-black/50"
              style={{ left: selPop.x, top: selPop.y }}
            >
              <button
                type="button"
                onClick={() => openAsk('ask', selPop.text)}
                className="rounded-md bg-action-500 px-2 py-1 text-[11px] font-medium text-on-action transition-colors hover:bg-action-400"
              >
                问 AI
              </button>
              <button
                type="button"
                onClick={() => openAsk('manual', selPop.text)}
                className="rounded-md bg-neutral-800 px-2 py-1 text-[11px] text-neutral-200 transition-colors hover:bg-neutral-700"
              >
                加笔记
              </button>
            </div>
          )}
        </div>
      </div>

      <AskNoteDialog
        open={!!askDialog}
        mode={askDialog?.mode ?? 'manual'}
        quote={askDialog?.quote ?? ''}
        originLabel="原文"
        parts={noteParts}
        initialPartKey={activeNotePartKey}
        insertHereLabel="加入原文笔记"
        onInsertHere={
          onInsertDocNote
            ? (content, quote, partKey) => {
                const part = noteParts?.find((p) => p.key === partKey)
                return onInsertDocNote(quote, content, { key: partKey, title: part?.title })
              }
            : undefined
        }
        onClose={() => setAskDialog(null)}
      />
    </div>
  )
}
