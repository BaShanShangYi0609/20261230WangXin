import { useEffect, useState } from 'react'
import type { DocLinkHit, TextbookLinkHit } from '../api/types'
import { cls } from '../lib/cls'

export interface JumpContext {
  nodeId: string
  text: string
  docHits: DocLinkHit[]
  textbookHits: TextbookLinkHit[]
}

interface Props {
  ctx: JumpContext
  onLocateDoc: (hit: DocLinkHit) => void
  onLocateTextbook: (hit: TextbookLinkHit) => void
  onClose: () => void
}

// 跳转时浮在预览右侧的小侧栏：列出当前知识点的全部原文 / 相关知识点命中，点哪条跳哪条
export default function JumpSidePanel({ ctx, onLocateDoc, onLocateTextbook, onClose }: Props) {
  const [active, setActive] = useState('')

  useEffect(() => {
    setActive('')
  }, [ctx])

  const docHits = ctx.docHits ?? []
  const tbHits = ctx.textbookHits ?? []

  return (
    <aside className="absolute right-2 top-2 z-30 flex max-h-[62vh] w-[270px] max-w-[86vw] flex-col overflow-hidden rounded-lg border border-neutral-700 bg-neutral-950/95 text-xs shadow-2xl shadow-black/60 backdrop-blur md:right-3 md:top-12 md:max-h-[calc(100%-4rem)] md:w-[290px]">
      <div className="flex shrink-0 items-start gap-2 border-b border-neutral-800 bg-neutral-900/80 px-2.5 py-2">
        <div className="min-w-0 flex-1">
          <div className="text-[10px] tracking-wide text-brand-300/80">本知识点相关位置</div>
          <div className="mt-0.5 line-clamp-2 text-[12px] font-medium leading-5 text-neutral-100">{ctx.text || '（空节点）'}</div>
        </div>
        <button
          type="button"
          onClick={onClose}
          title="关闭"
          className="shrink-0 rounded px-1 text-base leading-none text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
        >
          ×
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-2.5 py-2">
        <section>
          <div className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-neutral-400">
            <span>原文位置</span>
            <span className="rounded bg-neutral-800 px-1.5 text-[10px] text-neutral-300">{docHits.length} 处</span>
          </div>
          {docHits.length === 0 ? (
            <div className="rounded border border-neutral-800 px-2 py-1.5 text-[11px] leading-4 text-neutral-500">
              原文里没有找到对应位置
            </div>
          ) : (
            <ul className="space-y-1">
              {docHits.map((h, i) => {
                const key = `d-${i}`
                return (
                  <li key={key}>
                    <button
                      type="button"
                      onClick={() => {
                        setActive(key)
                        onLocateDoc(h)
                      }}
                      className={cls(
                        'block w-full rounded border px-2 py-1.5 text-left transition-colors',
                        active === key
                          ? 'border-brand-400/70 bg-brand-500/10'
                          : 'border-neutral-800 bg-neutral-900/60 hover:border-brand-400/50 hover:bg-neutral-800',
                      )}
                    >
                      <div className="line-clamp-2 text-[11.5px] leading-4 text-neutral-200">{h.snippet || '（无文字）'}</div>
                      <div className="mt-0.5 flex items-center justify-between gap-2 text-[10px] text-neutral-500">
                        <span className="truncate" title={h.section || '文档正文'}>
                          {h.section || '文档正文'}
                        </span>
                        <span className="shrink-0 text-brand-300">跳转 →</span>
                      </div>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </section>

        <section>
          <div className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-neutral-400">
            <span>相关知识点位置</span>
            <span className="rounded bg-neutral-800 px-1.5 text-[10px] text-neutral-300">{tbHits.length} 处</span>
          </div>
          {tbHits.length === 0 ? (
            <div className="rounded border border-neutral-800 px-2 py-1.5 text-[11px] leading-4 text-neutral-500">
              相关知识点里没有找到对应位置
            </div>
          ) : (
            <ul className="space-y-1">
              {tbHits.map((h, i) => {
                const key = `t-${i}`
                return (
                  <li key={key}>
                    <button
                      type="button"
                      onClick={() => {
                        setActive(key)
                        onLocateTextbook(h)
                      }}
                      className={cls(
                        'block w-full rounded border px-2 py-1.5 text-left transition-colors',
                        active === key
                          ? 'border-brand-400/70 bg-brand-500/10'
                          : 'border-neutral-800 bg-neutral-900/60 hover:border-brand-400/50 hover:bg-neutral-800',
                      )}
                    >
                      <div className="line-clamp-2 text-[11.5px] leading-4 text-neutral-200">{h.snippet || '（无文字）'}</div>
                      <div className="mt-0.5 flex items-center justify-between gap-2 text-[10px] text-neutral-500">
                        <span className="truncate" title={`${h.textbook_title}${h.section ? ` · ${h.section}` : ''}`}>
                          {h.textbook_title}
                          {h.section ? ` · ${h.section}` : ''}
                        </span>
                        <span className="shrink-0 text-brand-300">跳转 →</span>
                      </div>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      </div>
    </aside>
  )
}
