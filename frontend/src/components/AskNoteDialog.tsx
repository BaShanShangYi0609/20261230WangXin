import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { cls } from '../lib/cls'
import type { NotePart } from '../lib/noteParts'
import { usePaneScopedOverlay } from '../lib/paneScope'
import { useToast } from './Toast'

export type InsertResult = boolean | void | Promise<boolean | void>

interface Props {
  open: boolean
  /** ask = 先问 AI 再把回答插入；manual = 直接自己写笔记 */
  mode: 'ask' | 'manual'
  /** 选中的原文 / 相关知识点文字（为空表示不针对某段文字，附在末尾） */
  quote: string
  /** 额外上下文（如所在段落），传给 AI 用，不会展示得太长 */
  context?: string
  /** 手动模式下的预填笔记内容（比如把 AI 对话回答直接拿来当笔记） */
  seedText?: string
  /** 来源说明，例如「相关知识点」「原文」「知识点」 */
  originLabel?: string
  /** 当前模块可归属的部分（章节 / 知识点 / 图节点 / 步骤） */
  parts?: NotePart[]
  initialPartKey?: string
  /** 把笔记加入当前正在查看的模块（归属所选部分） */
  onInsertHere?: (content: string, quote: string, partKey: string) => InsertResult
  insertHereLabel?: string
  canInsertTextbook?: boolean
  canInsertDoc?: boolean
  onClose: () => void
  onInsertTextbook?: (content: string, quote: string) => InsertResult
  onInsertDoc?: (content: string, quote: string) => InsertResult
}

function short(s: string, n: number): string {
  const t = (s || '').replace(/\s+/g, ' ').trim()
  return t.length > n ? `${t.slice(0, n)}…` : t
}

// 「问 AI / 加笔记」对话框：选中一段文字 → 问 AI → 把回答（可改）插入相关知识点或原文当笔记
export default function AskNoteDialog({
  open,
  mode,
  quote,
  context,
  seedText,
  originLabel,
  parts,
  initialPartKey,
  onInsertHere,
  insertHereLabel,
  canInsertTextbook,
  canInsertDoc,
  onClose,
  onInsertTextbook,
  onInsertDoc,
}: Props) {
  const toast = useToast()
  const paneScoped = usePaneScopedOverlay()
  const providersQ = useQuery({ queryKey: ['ai-providers'], queryFn: api.listProviders, enabled: open })
  const providers = providersQ.data?.items ?? []
  const [providerId, setProviderId] = useState<number | null>(null)
  const effectiveProviderId = providerId ?? providersQ.data?.default_id ?? null
  const activeProvider = providers.find((p) => p.id === effectiveProviderId)

  const [question, setQuestion] = useState('')
  const [noteText, setNoteText] = useState('')
  const [partKey, setPartKey] = useState('')
  const [answer, setAnswer] = useState('')
  const [asking, setAsking] = useState(false)
  const [inserting, setInserting] = useState(false)
  const [error, setError] = useState('')
  const noteRef = useRef<HTMLTextAreaElement>(null)
  const requestSeqRef = useRef(0)

  // 每次打开 / 换选中文字时重置；answer 为空时焦点放到问题框
  useEffect(() => {
    // 关闭/换选区/重新打开都使上一轮 AI 请求失效，旧回答不能写进新一轮的笔记。
    requestSeqRef.current += 1
    if (!open) return
    const defaultQ = mode === 'ask' ? '请解释这段内容的意思，以及它在上下文中的作用。' : ''
    setQuestion(defaultQ)
    setNoteText(mode === 'manual' ? (seedText || '') : '')
    const available = parts || []
    setPartKey((initialPartKey && available.some((p) => p.key === initialPartKey) ? initialPartKey : available[0]?.key) || '')
    setAnswer('')
    setError('')
    setAsking(false)
    setInserting(false)
    setProviderId(null)
  }, [open, mode, quote, seedText, initialPartKey])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  async function askAI() {
    if (asking) return
    const q = question.trim()
    const ctx = [quote.trim(), (context || '').trim()].filter(Boolean).join('\n')
    if (!q && !ctx) {
      toast.push('先输入你的问题', 'err')
      return
    }
    const token = ++requestSeqRef.current
    setAsking(true)
    setError('')
    try {
      const res = await api.askAI({ question: q, context: ctx.slice(0, 3800), provider_id: effectiveProviderId })
      if (requestSeqRef.current !== token) return
      setAnswer(res.answer)
      setNoteText(res.answer)
      window.setTimeout(() => noteRef.current?.focus(), 30)
    } catch (e) {
      if (requestSeqRef.current !== token) return
      const msg = e instanceof Error ? e.message : '提问失败'
      setError(msg)
      toast.push(msg, 'err')
    } finally {
      if (requestSeqRef.current === token) setAsking(false)
    }
  }

  async function doInsert(kind: 'here' | 'textbook' | 'doc') {
    const text = noteText.trim()
    if (!text) {
      toast.push('笔记内容是空的：先提问或自己写一点内容', 'err')
      return
    }
    const token = ++requestSeqRef.current
    setAsking(false)
    setInserting(true)
    try {
      const ok =
        kind === 'here'
          ? await onInsertHere?.(text, quote, currentPartKey)
          : kind === 'textbook'
            ? await onInsertTextbook?.(text, quote)
            : await onInsertDoc?.(text, quote)
      if (requestSeqRef.current !== token) return
      if (ok === false) return
      onClose()
    } catch (e) {
      if (requestSeqRef.current === token) toast.push(e instanceof Error ? e.message : '插入笔记失败', 'err')
    } finally {
      if (requestSeqRef.current === token) setInserting(false)
    }
  }

  const hasQuote = !!quote.trim()
  const currentPartKey = (parts || []).some((p) => p.key === partKey) ? partKey : parts?.[0]?.key || ''
  const selectedPart = (parts || []).find((p) => p.key === currentPartKey)

  return (
    <div className={cls(paneScoped ? 'absolute' : 'fixed', 'inset-0 z-[65] flex items-start justify-center overflow-y-auto bg-black/60 p-3 md:items-center')} onClick={onClose}>
      <div
        className="my-auto flex max-h-[92vh] w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-neutral-700 bg-neutral-900 text-neutral-100 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-neutral-800 px-4 py-3">
          <div className="min-w-0">
            <div className="text-sm font-semibold">{mode === 'ask' ? '问 AI' : '添加笔记'}</div>
            <div className="mt-0.5 truncate text-[11px] text-neutral-500">
              {originLabel ? `所属模块：${originLabel}` : '可以归属到具体部分的笔记'}
              {selectedPart ? ` · ${selectedPart.title}` : ''}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="shrink-0 rounded-md px-2 py-1 text-xs text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
          >
            关闭
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {parts && parts.length > 0 && (
            <label className="mb-2 block">
              <span className="mb-1 block text-[11px] font-medium text-neutral-400">
                所属部分 <span className="font-normal text-neutral-600">（这条笔记属于{originLabel || '当前模块'}的哪一部分）</span>
              </span>
              <select
                value={currentPartKey}
                onChange={(e) => setPartKey(e.target.value)}
                disabled={asking || inserting}
                aria-label="笔记所属部分"
                className="h-9 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-2.5 text-[13px] text-neutral-100 outline-none focus:border-brand-400/60 disabled:opacity-60"
              >
                {parts.map((p) => (
                  <option key={p.key} value={p.key}>
                    {p.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          {hasQuote && (
            <div className="rounded-lg border border-brand-400/25 bg-brand-500/10 px-3 py-2 text-[12px] leading-5 text-brand-100">
              <span className="mr-1 text-brand-300/80">选中：</span>
              {short(quote, 180)}
            </div>
          )}

          {mode === 'ask' && (
            <div className="mt-3">
              <div className="mb-1.5 flex items-center gap-2">
                <span className="text-[11px] text-neutral-500">问 AI</span>
                {providers.length > 0 && (
                  <select
                    value={effectiveProviderId ?? ''}
                    onChange={(e) => setProviderId(e.target.value ? Number(e.target.value) : null)}
                    disabled={asking}
                    title="选择回答用的 AI"
                    className="h-6 min-w-0 max-w-[75%] truncate rounded border border-neutral-700 bg-neutral-900 px-1.5 text-[11px] text-neutral-300 outline-none focus:border-brand-400/60"
                  >
                    {providers.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} · {p.model}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <textarea
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                rows={2}
                disabled={asking || inserting}
                placeholder="想问什么？比如：这里为什么这样写？这个概念是什么意思？"
                className="w-full resize-y rounded-lg border border-neutral-700 bg-neutral-950 px-2.5 py-2 text-[13px] leading-relaxed text-neutral-100 outline-none placeholder:text-neutral-600 focus:border-brand-400/60 disabled:opacity-60"
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                    e.preventDefault()
                    void askAI()
                  }
                }}
              />
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void askAI()}
                  disabled={asking || inserting}
                  className="h-8 rounded-md bg-action-500 px-3.5 text-xs font-medium text-on-action transition-colors hover:bg-action-400 disabled:opacity-50"
                >
                  {asking ? 'AI 思考中…（通常几秒）' : answer ? '再问一次' : '提问 AI'}
                </button>
                <span className="text-[11px] text-neutral-600">
                  Ctrl+Enter 发送{activeProvider && asking ? ` · ${activeProvider.name}` : ''}
                </span>
              </div>
              {error && (
                <div className="mt-2 rounded-md border border-rose-400/30 bg-rose-500/10 px-2.5 py-2 text-xs leading-5 text-rose-200">
                  {error}
                </div>
              )}
              {asking && (
                <div className="mt-3 flex items-center gap-2 text-xs text-neutral-400">
                  <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-brand-400" />
                  {activeProvider ? `${activeProvider.name} 正在回答…` : 'AI 正在回答…'}
                </div>
              )}
            </div>
          )}

          <div className="mt-3">
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[11px] text-neutral-500">
                {mode === 'ask' ? '笔记内容（AI 回答，插入前可以自己改）' : '笔记内容'}
              </span>
              <span className={cls('text-[11px]', noteText.trim() ? 'text-neutral-500' : 'text-neutral-600')}>
                {noteText.trim().length} 字 · 插入后显示为浅红色小字楷体
              </span>
            </div>
            <textarea
              ref={noteRef}
              value={noteText}
              onChange={(e) => setNoteText(e.target.value)}
              rows={mode === 'ask' ? 5 : 4}
              disabled={asking || inserting}
              placeholder="这里写笔记内容；也可以先点「提问 AI」让它帮你写，再删改成自己的话…"
              className="w-full resize-y rounded-lg border border-neutral-700 bg-neutral-950 px-2.5 py-2 text-[13px] leading-relaxed text-neutral-100 outline-none placeholder:text-neutral-600 focus:border-brand-400/60 disabled:opacity-60"
            />
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-neutral-800 px-4 py-3">
          {noteText.trim() && (
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard?.writeText(noteText).then(
                  () => toast.push('已复制', 'ok'),
                  () => toast.push('复制失败，请手动选中复制', 'err'),
                )
              }}
              className="h-8 rounded-md bg-neutral-800 px-3 text-xs text-neutral-300 transition-colors hover:bg-neutral-700"
            >
              复制
            </button>
          )}
          {onInsertHere && (
            <button
              type="button"
              onClick={() => void doInsert('here')}
              disabled={asking || inserting}
              className="h-8 rounded-md bg-action-500 px-3 text-xs font-medium text-on-action transition-colors hover:bg-action-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {inserting ? '插入中…' : insertHereLabel || `加入${originLabel || ''}笔记`}
            </button>
          )}
          {canInsertTextbook && onInsertTextbook && (
            <button
              type="button"
              onClick={() => void doInsert('textbook')}
              disabled={asking || inserting}
              className={cls(
                'h-8 rounded-md px-3 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50',
                onInsertHere
                  ? 'bg-neutral-800 text-neutral-200 hover:bg-neutral-700'
                  : 'bg-action-500 text-on-action hover:bg-action-400',
              )}
            >
              {inserting ? '插入中…' : '插入相关知识点笔记'}
            </button>
          )}
          {canInsertDoc && onInsertDoc && (
            <button
              type="button"
              onClick={() => void doInsert('doc')}
              disabled={asking || inserting}
              className={cls(
                'h-8 rounded-md px-3 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50',
                canInsertTextbook || !!onInsertHere
                  ? 'bg-neutral-800 text-neutral-200 hover:bg-neutral-700'
                  : 'bg-action-500 text-on-action hover:bg-action-400',
              )}
            >
              {inserting ? '插入中…' : '插入原文笔记'}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
