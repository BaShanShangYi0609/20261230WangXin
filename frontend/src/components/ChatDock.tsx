import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import type { ChatMessageOut } from '../api/types'
import { useMediaQuery } from '../hooks/useMediaQuery'
import { cls } from '../lib/cls'
import AskNoteDialog, { type InsertResult } from './AskNoteDialog'
import { useToast } from './Toast'

interface Props {
  /** 点「用作相关知识点主题」时把这段文字交给工作台，由它切到相关知识点页并填进主题框 */
  onUseAsTopic: (text: string) => void
  /** 把笔记插进当前相关知识点 / 原文（工作台统一处理保存与刷新） */
  onInsertTextbook?: (quote: string, content: string) => InsertResult
  onInsertDoc?: (quote: string, content: string) => InsertResult
}

type Msg = ChatMessageOut & { pending?: boolean; failed?: boolean }

const SIZE_KEY = 'wl:chatSize'
const DEFAULT_SIZE = { w: 400, h: 560 }

function clampChatSize(w: number, h: number): { w: number; h: number } {
  const vw = typeof window === 'undefined' ? 1440 : window.innerWidth
  const vh = typeof window === 'undefined' ? 900 : window.innerHeight
  const maxW = Math.max(320, Math.min(920, vw - 24))
  const maxH = Math.max(320, Math.min(900, vh - 24))
  return {
    w: Math.round(Math.min(Math.max(320, w), maxW)),
    h: Math.round(Math.min(Math.max(320, h), maxH)),
  }
}

function loadSize(): { w: number; h: number } {
  try {
    const raw = localStorage.getItem(SIZE_KEY)
    if (!raw) return DEFAULT_SIZE
    const o = JSON.parse(raw) as { w?: number; h?: number }
    const w = Number(o.w)
    const h = Number(o.h)
    if (!Number.isFinite(w) || !Number.isFinite(h)) return DEFAULT_SIZE
    return clampChatSize(w, h)
  } catch {
    return DEFAULT_SIZE
  }
}

const EXAMPLES = ['我想整理一份关于项目管理的培训资料', '帮我梳理一下这份文档里的关键步骤', '我想把这段工作流程画成流程图']

// 「AI 细化问题」悬浮对话框：用户一句话描述 → AI 反问澄清 → 给出「细化后的描述」，可一键用作相关知识点主题
export default function ChatDock({ onUseAsTopic, onInsertTextbook, onInsertDoc }: Props) {
  const isMobile = useMediaQuery('(max-width: 767px)')
  const toast = useToast()

  const [open, setOpen] = useState(false)
  const [sessionId, setSessionId] = useState<number | null>(null)
  const [messages, setMessages] = useState<Msg[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [loading, setLoading] = useState(false)
  const [size, setSize] = useState(loadSize)
  const [resizing, setResizing] = useState(false)
  const dockRef = useRef<HTMLDivElement>(null)
  const resizeRef = useRef<{
    pointerId: number
    startX: number
    startY: number
    startW: number
    startH: number
    frame: number | null
    latestW: number
    latestH: number
  } | null>(null)
  const sizeRef = useRef(size)
  if (!resizeRef.current) sizeRef.current = size
  const [noteDraft, setNoteDraft] = useState<{ text: string; seq: number } | null>(null)
  const loadSeqRef = useRef(0)
  const bottomRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  // 用户自配的 AI 列表；不选就用默认那个
  const providersQ = useQuery({ queryKey: ['ai-providers'], queryFn: api.listProviders })
  const providers = providersQ.data?.items ?? []
  const [providerId, setProviderId] = useState<number | null>(null)
  const effectiveProviderId = providerId ?? providersQ.data?.default_id ?? null
  const activeProvider = providers.find((p) => p.id === effectiveProviderId)

  // 打开面板时拉最近会话。每次加载都有编号，关闭/新对话/发送会让旧的异步结果失效。
  useEffect(() => {
    if (!open || sending) return
    const seq = ++loadSeqRef.current
    let cancelled = false
    setLoading(true)
    api
      .chatSessions()
      .then(async (list) => {
        if (cancelled || seq !== loadSeqRef.current) return
        const first = list.items[0]
        if (!first) return
        const res = await api.chatMessages(first.id)
        if (cancelled || seq !== loadSeqRef.current) return
        setSessionId(first.id)
        setMessages(res.messages)
      })
      .catch(() => {
        /* 后端暂时连不上就先空着，发送时会有明确报错 */
      })
      .finally(() => {
        if (!cancelled && seq === loadSeqRef.current) setLoading(false)
      })
    return () => {
      cancelled = true
    }
    // 只在打开/关闭时触发；sending 变化不重拉，避免覆盖正在发送的消息。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  // 新消息滚到底
  useEffect(() => {
    if (!open) return
    bottomRef.current?.scrollIntoView({ block: 'end', behavior: 'smooth' })
  }, [messages, open])

  // 打开后聚焦输入框（桌面端）
  useEffect(() => {
    if (open && !isMobile) inputRef.current?.focus()
  }, [open, isMobile])

  async function send() {
    const content = input.trim()
    if (!content || sending || loading) return
    loadSeqRef.current += 1
    const tempId = -Date.now()
    const nowIso = new Date().toISOString()
    setMessages((prev) => [...prev, { id: tempId, role: 'user', content, created_at: nowIso, pending: true }])
    setInput('')
    setSending(true)
    try {
      const res = await api.sendChat(content, sessionId, effectiveProviderId)
      setSessionId(res.session_id)
      setMessages((prev) => [...prev.filter((m) => m.id !== tempId), res.user_message, res.assistant_message])
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '发送失败', 'err')
      setMessages((prev) => prev.map((m) => (m.id === tempId ? { ...m, pending: false, failed: true } : m)))
    } finally {
      setSending(false)
    }
  }

  function newChat() {
    loadSeqRef.current += 1
    setLoading(false)
    setSessionId(null)
    setMessages([])
    setInput('')
    toast.push('已开启新对话', 'ok')
  }

  function useAsTopic(text: string) {
    onUseAsTopic(text)
    toast.push('已带入相关知识点主题输入框', 'ok')
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    // 输入法组字过程中的回车不算发送
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void send()
    }
  }

  // 窗口缩小时把对话框平滑收进视口，避免固定尺寸溢出后被裁掉。
  useEffect(() => {
    const onWindowResize = () => {
      if (resizeRef.current) return
      setSize((prev) => {
        const next = clampChatSize(prev.w, prev.h)
        if (next.w === prev.w && next.h === prev.h) return prev
        sizeRef.current = next
        try {
          localStorage.setItem(SIZE_KEY, JSON.stringify(next))
        } catch {
          // 记不住也不影响使用
        }
        return next
      })
    }
    window.addEventListener('resize', onWindowResize)
    return () => window.removeEventListener('resize', onWindowResize)
  }, [])

  // 关闭面板或卸载时收尾尚未执行的动画帧，避免下次打开沿用旧的拖动状态。
  useEffect(() => {
    if (open) return
    const drag = resizeRef.current
    if (drag?.frame != null) window.cancelAnimationFrame(drag.frame)
    resizeRef.current = null
    setResizing(false)
  }, [open])

  // 拖左上角调大小：每一帧最多写一次尺寸，拖动中只改 DOM，不重渲染整块消息列表；
  // 松手才更新 React state 并写入 localStorage。
  function startResize(e: ReactPointerEvent<HTMLDivElement>) {
    e.preventDefault()
    e.stopPropagation()
    try {
      e.currentTarget.setPointerCapture(e.pointerId)
    } catch {
      // 某些旧浏览器不支持 pointer capture，仍可继续拖动（鼠标在窗口内有效）。
    }
    const start = sizeRef.current
    resizeRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      startW: start.w,
      startH: start.h,
      frame: null,
      latestW: start.w,
      latestH: start.h,
    }
    setResizing(true)
  }

  function moveResize(e: ReactPointerEvent<HTMLDivElement>) {
    const drag = resizeRef.current
    if (!drag || drag.pointerId !== e.pointerId) return
    const next = clampChatSize(drag.startW - (e.clientX - drag.startX), drag.startH - (e.clientY - drag.startY))
    drag.latestW = next.w
    drag.latestH = next.h
    if (drag.frame !== null) return
    drag.frame = window.requestAnimationFrame(() => {
      const current = resizeRef.current
      if (!current) return
      current.frame = null
      sizeRef.current = { w: current.latestW, h: current.latestH }
      if (dockRef.current) {
        dockRef.current.style.width = `${current.latestW}px`
        dockRef.current.style.height = `${current.latestH}px`
      }
    })
  }

  function finishResize(e: ReactPointerEvent<HTMLDivElement>) {
    const drag = resizeRef.current
    if (!drag || drag.pointerId !== e.pointerId) return
    if (drag.frame !== null) {
      window.cancelAnimationFrame(drag.frame)
      drag.frame = null
    }
    const finalSize = clampChatSize(drag.latestW, drag.latestH)
    sizeRef.current = finalSize
    if (dockRef.current) {
      dockRef.current.style.width = `${finalSize.w}px`
      dockRef.current.style.height = `${finalSize.h}px`
    }
    try {
      e.currentTarget.releasePointerCapture(e.pointerId)
    } catch {
      // 指针已释放。
    }
    resizeRef.current = null
    try {
      localStorage.setItem(SIZE_KEY, JSON.stringify(finalSize))
    } catch {
      // 记不住也不影响使用
    }
    setSize(finalSize)
    setResizing(false)
  }

  return (
    <>
      {!open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="fixed bottom-20 right-4 z-40 flex h-11 items-center gap-1.5 rounded-full bg-action-500 px-4 text-sm font-medium text-on-action shadow-lg shadow-black/40 transition-colors hover:bg-action-400 md:bottom-6"
          title="和 AI 对话，把问题描述得更详细"
        >
          AI 细化问题
        </button>
      )}

      {open && (
        <div
          ref={dockRef}
          className={cls(
            'fixed z-50 flex flex-col overflow-hidden border border-neutral-700 bg-neutral-900 text-neutral-100 shadow-2xl shadow-black/60',
            isMobile
              ? 'inset-0'
              : 'bottom-4 right-4 max-h-[calc(100vh-2rem)] max-w-[calc(100vw-2rem)] rounded-2xl',
          )}
          style={
            isMobile
              ? undefined
              : {
                  width: size.w,
                  height: size.h,
                  transition: resizing
                    ? 'none'
                    : 'width 180ms cubic-bezier(0.22, 1, 0.36, 1), height 180ms cubic-bezier(0.22, 1, 0.36, 1)',
                  willChange: resizing ? 'width, height' : undefined,
                }
          }
        >
          {/* 桌面端：左上角拖动调大小 */}
          {!isMobile && (
            <div
              onPointerDown={startResize}
              onPointerMove={moveResize}
              onPointerUp={finishResize}
              onPointerCancel={finishResize}
              title="按住拖拽调整对话框大小"
              className="absolute left-0 top-0 z-10 h-8 w-8 cursor-nwse-resize touch-none select-none"
            >
              <div className="absolute left-1.5 top-1.5 h-3 w-3 border-l-2 border-t-2 border-neutral-600 opacity-70" />
            </div>
          )}
          {/* 头部 */}
          <div className={cls('flex h-12 shrink-0 items-center gap-2 border-b border-neutral-800 px-3', !isMobile && 'pl-8')}>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">AI 细化问题</div>
              <div className="truncate text-[11px] text-neutral-500">把一句话聊成详细需求，再拿去做相关知识点 / 流程图</div>
            </div>
            <button
              type="button"
              onClick={newChat}
              disabled={sending}
              className="shrink-0 rounded-md px-2 py-1 text-xs text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100 disabled:opacity-40"
            >
              新对话
            </button>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="shrink-0 rounded-md px-2 py-1 text-xs text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
            >
              关闭
            </button>
          </div>

          {/* 用哪个 AI 聊 */}
          {providers.length > 0 && (
            <div className="flex shrink-0 items-center gap-2 border-b border-neutral-800 px-3 py-1.5">
              <span className="shrink-0 text-[11px] text-neutral-500">AI</span>
              <select
              value={effectiveProviderId ?? ''}
              onChange={(e) => setProviderId(e.target.value ? Number(e.target.value) : null)}
              disabled={sending || loading}
                title="选择对话用的 AI"
                className="h-6 min-w-0 max-w-[74%] truncate rounded border border-neutral-700 bg-neutral-900 px-1.5 text-[11px] text-neutral-300 outline-none focus:border-brand-400/60"
              >
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} · {p.model}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* 消息区 */}
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 py-3">
            {loading && <div className="text-center text-xs text-neutral-500">加载对话…</div>}
            {!loading && messages.length === 0 && (
              <div className="space-y-2">
                <p className="text-[13px] leading-relaxed text-neutral-400">
                  先随便说一句你想做什么，描述得糙也没关系。我会问你几个问题，帮你把它补成一段详细的需求描述。
                </p>
                <div className="space-y-1.5">
                  {EXAMPLES.map((ex) => (
                    <button
                      key={ex}
                      type="button"
                      onClick={() => setInput(ex)}
                      className="block w-full rounded-lg border border-neutral-800 bg-neutral-950/60 px-2.5 py-1.5 text-left text-xs text-neutral-300 transition-colors hover:border-neutral-700 hover:text-neutral-100"
                    >
                      {ex}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((m) => (
              <div key={m.id} className={cls('flex flex-col', m.role === 'user' ? 'items-end' : 'items-start')}>
                <div
                  className={cls(
                    'max-w-[88%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-[13px] leading-relaxed',
                    m.role === 'user'
                      ? 'bg-brand-500/15 text-brand-50 ring-1 ring-brand-400/20'
                      : 'bg-neutral-800 text-neutral-100',
                    m.failed && 'opacity-70 ring-1 ring-rose-400/50',
                  )}
                >
                  {m.content}
                </div>
                {m.pending && <div className="mt-1 text-[11px] text-neutral-500">发送中…</div>}
                {m.failed && <div className="mt-1 text-[11px] text-rose-400">发送失败，可重新发送</div>}
                {m.role === 'assistant' && !m.pending && (
                  <div className="mt-1 flex gap-2">
                    <button
                      type="button"
                      onClick={() => useAsTopic(m.content)}
                      className="rounded-md bg-neutral-800 px-2 py-1 text-[11px] text-brand-200 transition-colors hover:bg-neutral-700"
                    >
                      用作相关知识点主题
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        void navigator.clipboard?.writeText(m.content).then(
                          () => toast.push('已复制', 'ok'),
                          () => toast.push('复制失败，请手动选中复制', 'err'),
                        )
                      }}
                      className="rounded-md bg-neutral-800 px-2 py-1 text-[11px] text-neutral-300 transition-colors hover:bg-neutral-700"
                    >
                      复制
                    </button>
                    {(onInsertTextbook || onInsertDoc) && (
                      <button
                        type="button"
                        onClick={() => setNoteDraft({ text: m.content, seq: Date.now() })}
                        className="rounded-md bg-neutral-800 px-2 py-1 text-[11px] text-brand-200 transition-colors hover:bg-neutral-700"
                        title="把这段回答插入相关知识点或原文作为笔记"
                      >
                        插入笔记
                      </button>
                    )}
                  </div>
                )}
              </div>
            ))}

            {sending && (
              <div className="flex items-center gap-2 text-[13px] text-neutral-400">
                <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-brand-400" />
                {activeProvider ? `${activeProvider.name} 正在思考…` : 'AI 正在思考…'}
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          {/* 输入区 */}
          <div className="shrink-0 border-t border-neutral-800 p-2.5">
            <div className="flex items-end gap-2">
              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={onKeyDown}
                rows={2}
                maxLength={4000}
                disabled={sending || loading}
                placeholder={loading ? '正在加载最近对话…' : '描述你的问题或需求，Enter 发送，Shift+Enter 换行'}
                className="min-h-[44px] flex-1 resize-none rounded-lg border border-neutral-700 bg-neutral-950 px-2.5 py-2 text-[13px] leading-relaxed text-neutral-100 outline-none placeholder:text-neutral-600 focus:border-brand-400/60 disabled:opacity-60"
              />
              <button
                type="button"
                onClick={() => void send()}
                disabled={sending || loading || !input.trim()}
                className="h-10 shrink-0 rounded-lg bg-action-500 px-3.5 text-sm font-medium text-on-action transition-colors hover:bg-action-400 disabled:cursor-not-allowed disabled:opacity-40"
              >
                发送
              </button>
            </div>
          </div>
        </div>
      )}

      <AskNoteDialog
        open={!!noteDraft}
        mode="manual"
        quote=""
        seedText={noteDraft?.text ?? ''}
        originLabel="AI 对话"
        canInsertTextbook={!!onInsertTextbook}
        canInsertDoc={!!onInsertDoc}
        onClose={() => setNoteDraft(null)}
        onInsertTextbook={(content, quote) => onInsertTextbook?.(quote, content)}
        onInsertDoc={(content, quote) => onInsertDoc?.(quote, content)}
      />
    </>
  )
}
