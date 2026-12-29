import { useEffect, useState } from 'react'
import type { GenKind } from '../lib/genReq'
import { cls } from '../lib/cls'
import { usePaneScopedOverlay } from '../lib/paneScope'

interface Props {
  open: boolean
  kind: GenKind
  /** 当前文档是代码项目时给个提示：默认已带代码模式要求 */
  codeDoc?: boolean
  value: string
  submitLabel?: string
  onSave: (text: string) => void
  onClose: () => void
}

const META: Record<
  GenKind,
  { title: string; desc: string; placeholder: string; presets: string[] }
> = {
  textbook: {
    title: '自定义相关知识点要求',
    desc: '这里写的要求会追加到 AI 提示词里，优先于默认要求（面向对象、详略、风格、必须包含或不要的内容）。',
    placeholder:
      '例如：面向零基础，按代码文件顺序逐文件讲解；每个主要函数都配一段小例子；术语第一次出现都要解释；总字数控制在 3000 字内…',
    presets: ['面向零基础，通俗易懂', '按代码文件顺序逐文件讲解', '每个函数都配一个小例子', '突出常见错误和调试方法'],
  },
  diagram: {
    title: '自定义流程图要求',
    desc: '写清楚你想要的图：图种（流程图 / 时序图）、从哪开始到哪结束、重点画哪些分支或调用。',
    placeholder:
      '例如：画代码执行流程图，从 setup 初始化开始，包含 loop 主循环、条件分支和主要函数调用；节点里写函数名，最多 15 个节点…',
    presets: ['画代码执行流程图', '从程序入口到结束按顺序画', '突出条件分支和循环', '节点里写函数名和关键语句'],
  },
  tree: {
    title: '自定义知识树要求',
    desc: '写清楚知识树要怎么组织：按功能模块还是按文件、要重点展开哪些知识点、面向什么水平。',
    placeholder:
      '例如：顶层按功能模块划分；每个模块列出用到的函数和对应知识点；多列易错点和调试方法；尽量覆盖代码全部知识点…',
    presets: ['按功能模块组织顶层概念', '覆盖代码涉及的全部知识点', '突出易错点和调试方法', '按代码文件结构组织'],
  },
}

export default function GenRequirementDialog({ open, kind, codeDoc, value, submitLabel = '保存要求', onSave, onClose }: Props) {
  const paneScoped = usePaneScopedOverlay()
  const [text, setText] = useState(value)
  const meta = META[kind]

  useEffect(() => {
    if (open) setText(value)
  }, [open, value])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  function appendPreset(p: string) {
    setText((prev) => {
      const cur = prev.trim()
      if (cur.includes(p)) return cur
      return cur ? `${cur}；${p}` : p
    })
  }

  return (
    <div className={cls(paneScoped ? 'absolute' : 'fixed', 'inset-0 z-50 flex items-center justify-center bg-black/60 p-4')} onClick={onClose}>
      <div
        className="flex max-h-[88vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border border-neutral-700 bg-neutral-900 text-neutral-100 shadow-2xl shadow-black/60"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-neutral-800 px-4 py-3">
          <div className="text-sm font-medium">{meta.title}</div>
          <button
            type="button"
            onClick={onClose}
            className="rounded px-1.5 py-0.5 text-lg leading-none text-neutral-400 hover:bg-neutral-800 hover:text-neutral-100"
          >
            ×
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          <div className="text-xs leading-5 text-neutral-400">{meta.desc}</div>
          {codeDoc && (
            <div className="mt-2 rounded-md border border-violet-400/30 bg-violet-500/10 px-2.5 py-2 text-[11px] leading-5 text-violet-200">
              当前是代码项目：默认已要求知识树 / 相关知识点覆盖代码涉及的全部知识点，流程图默认画代码执行流程图。下面可以再补充你的要求，也可以覆盖默认侧重点。
            </div>
          )}
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={6}
            autoFocus
            placeholder={meta.placeholder}
            className="mt-3 w-full resize-y rounded-md border border-neutral-700 bg-neutral-950 px-3 py-2 text-[13px] leading-6 text-neutral-100 outline-none placeholder:text-neutral-600 focus:border-brand-400/60"
          />
          <div className="mt-2 flex flex-wrap gap-1.5">
            {meta.presets.map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => appendPreset(p)}
                className="rounded-full border border-neutral-700 bg-neutral-800/70 px-2 py-0.5 text-[11px] text-neutral-300 transition-colors hover:border-brand-400/50 hover:text-brand-200"
              >
                + {p}
              </button>
            ))}
          </div>
        </div>
        <div className="flex items-center justify-between gap-2 border-t border-neutral-800 px-4 py-3">
          <button
            type="button"
            onClick={() => setText('')}
            className="rounded px-2 py-1 text-xs text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-200"
          >
            清空 / 恢复默认
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="h-8 rounded-md bg-neutral-800 px-3 text-xs text-neutral-200 transition-colors hover:bg-neutral-700"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => {
                onSave(text.trim())
                onClose()
              }}
              className="h-8 rounded-md bg-action-500 px-3 text-xs font-medium text-on-action transition-colors hover:bg-action-400"
            >
              {submitLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
