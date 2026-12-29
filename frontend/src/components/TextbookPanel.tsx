import type { ReactNode } from 'react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { DocumentOut, TeachingReqBody, TextbookList, TextbookOut, TreeNode } from '../api/types'
import { useAutosaveDraft } from '../hooks/useAutosaveDraft'
import { useMediaQuery } from '../hooks/useMediaQuery'
import { applyReaderZoom, useAppearance } from '../lib/appearance'
import { cls } from '../lib/cls'
import { loadGenRequirement, requirementPayload, saveGenRequirement } from '../lib/genReq'
import { keywordCandidates } from '../lib/keyword'
import { insertNoteIntoMarkdown } from '../lib/note'
import { nearestTextbookPart, textbookNoteParts } from '../lib/noteParts'
import { saveBlob } from '../lib/saveFile'
import { applyTextbookNotes } from '../lib/textbookNotes'
import AskNoteDialog, { type InsertResult } from './AskNoteDialog'
import GenRequirementDialog from './GenRequirementDialog'
import { useToast } from './Toast'

interface LocateSeed {
  seq: number
  /** 匹配结果所在的相关知识点；不是当前相关知识点时先切过去再定位 */
  textbook_id?: number
  /** 命中段落整段文字（优先按它定位） */
  entity_text?: string
  /** 命中句子 / 小标题 */
  match_text?: string
  /** 所属小节标题（兜底定位） */
  heading?: string
  section?: string
  snippet?: string
}

interface Props {
  doc: DocumentOut
  selectedNode: TreeNode | null
  /** 从「AI 细化问题」面板点「用作相关知识点主题」带过来的文本，n 是点击序号 */
  topicSeed: { text: string; n: number } | null
  /** 从知识树知识点点「相关知识点」或右侧对应列表传来的定位请求，seq 变了就执行一次 */
  locateSeed?: LocateSeed | null
  /** 从其它面板（知识树 / 流程图 / AI 对话）发起「插入相关知识点笔记」，seq 变了就往 Markdown 里插一段笔记 */
  noteSeed?: { seq: number; quote: string; content: string } | null
  /** 把「插入相关知识点笔记」是否成功告诉工作台，失败时提问弹窗保持打开，内容不丢 */
  onNoteSeedHandled?: (seq: number, ok: boolean) => void
  /** 选段问 AI 后选择「插入原文笔记」时交给工作台保存到原文笔记表 */
  onInsertDocNote?: (quote: string, content: string) => InsertResult
}

type Scope = 'node' | 'subtree' | 'document' | 'topic'

// 相关知识点面板：默认只看成品预览（整屏宽）；点「编辑」切到 Markdown 编辑器（自动保存），点「完成」回到预览
export default function TextbookPanel({
  doc,
  selectedNode,
  topicSeed,
  locateSeed,
  noteSeed,
  onNoteSeedHandled,
}: Props) {
  const qc = useQueryClient()
  const toast = useToast()
  const isMobile = useMediaQuery('(max-width: 767px)')
  const [appearance] = useAppearance()

  const listQ = useQuery({
    queryKey: ['textbooks', doc.id],
    queryFn: () => api.listTextbooks(doc.id),
  })
  const textbooks: TextbookOut[] = listQ.data?.items ?? []

  // 用户自配的 AI 列表（生成时可单独指定用哪个；不选就用默认的）
  const providersQ = useQuery({ queryKey: ['ai-providers'], queryFn: api.listProviders })
  const providers = providersQ.data?.items ?? []
  const [providerId, setProviderId] = useState<number | null>(null)
  const effectiveProviderId = providerId ?? providersQ.data?.default_id ?? null
  const activeProvider = providers.find((p) => p.id === effectiveProviderId)

  const [activeId, setActiveId] = useState<number | null>(null)
  const active = textbooks.find((t) => t.id === activeId) ?? textbooks[0]

  // 编辑区本地状态
  const [title, setTitle] = useState('')
  const [md, setMd] = useState('')
  const [previewHtml, setPreviewHtml] = useState('')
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
      if (id == null) throw new Error('还没有相关知识点，无法保存')
      const updated = await api.updateTextbook(id, {
        title: snapshot.title.trim() || active?.title || '未命名相关知识点',
        markdown: snapshot.md,
      })
      // 只更新缓存里这一条，不整页刷新，避免打断正在输入的光标。
      qc.setQueryData<TextbookList>(['textbooks', doc.id], (old) =>
        old ? { items: old.items.map((t) => (t.id === updated.id ? updated : t)) } : old,
      )
      return updated.id
    },
    onSaved: (opts) => {
      if (!opts.silent) toast.push('已保存', 'ok')
    },
    onError: (error) => toast.push(error instanceof Error ? error.message : '保存失败', 'err'),
  })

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
  // 划词浮条 & 「问 AI / 加笔记」对话框
  const [selectionPop, setSelectionPop] = useState<{ text: string; x: number; y: number } | null>(null)
  const [askDialog, setAskDialog] = useState<{ mode: 'ask' | 'manual'; quote: string; seq: number; partKey?: string } | null>(null)
  const lastNoteSeqRef = useRef(0)
  const noteParts = useMemo(() => textbookNoteParts(md), [md])
  const notesQ = useQuery({
    queryKey: ['notes', doc.id, 'textbook', active?.id ?? null],
    queryFn: () => api.listNotes(doc.id, { targetType: 'textbook', targetId: active!.id }),
    enabled: !!active,
  })
  const moduleNotes = useMemo(() => notesQ.data?.items ?? [], [notesQ.data])

  function openAsk(mode: 'ask' | 'manual', quote: string, partKey?: string) {
    setSelectionPop(null)
    setAskDialog({ mode, quote, seq: Date.now(), partKey: partKey ?? nearestTextbookPart(md, quote) })
  }

  // 把一段笔记插入当前相关知识点 Markdown（紧跟 quote 后面，找不到就附在末尾）；停笔自动保存
  function addNoteToTextbook(quote: string, content: string, okMessage = '笔记已插入相关知识点（停笔会自动保存）') {
    if (!active) {
      toast.push('还没有相关知识点：先在「相关知识点」页新建或生成一份，再插入笔记', 'err')
      return false
    }
    setMd((prev) => insertNoteIntoMarkdown(prev, quote, content))
    markEdited()
    setView('preview')
    toast.push(okMessage, 'ok')
    return true
  }

  async function insertModuleNote(content: string, quote: string, partKey: string): Promise<boolean> {
    if (!active) {
      toast.push('还没有相关知识点，无法加入相关知识点笔记', 'err')
      return false
    }
    const part = noteParts.find((p) => p.key === partKey)
    try {
      await api.createNote({
        doc_id: doc.id,
        quote,
        content,
        source: 'manual',
        target_type: 'textbook',
        target_id: active.id,
        section_key: partKey,
        section_title: part?.title || '',
      })
      await qc.invalidateQueries({ queryKey: ['notes', doc.id, 'textbook', active.id] })
      toast.push(`已加入相关知识点笔记 · ${part?.title || '本部分'}`, 'ok')
      return true
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '加入相关知识点笔记失败', 'err')
      return false
    }
  }

  async function removeModuleNote(noteId: number) {
    if (!active) return
    try {
      await api.deleteNote(noteId)
      await qc.invalidateQueries({ queryKey: ['notes', doc.id, 'textbook', active.id] })
      toast.push('已删除笔记', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '删除笔记失败', 'err')
    }
  }

  // 自定义生成要求（对话框里填，存 localStorage，随请求发给后端）
  const [requirement, setRequirement] = useState(() => loadGenRequirement(doc.id, 'textbook'))
  const [reqOpen, setReqOpen] = useState(false)
  useEffect(() => {
    setRequirement(loadGenRequirement(doc.id, 'textbook'))
  }, [doc.id])

  // 「章节定位」侧栏：从 Markdown 里抽 # ~ #### 标题（桌面默认展开，手机默认收起）
  const [tocOpen, setTocOpen] = useState(!isMobile)
  const outline = useMemo(() => {
    const out: { key: string; text: string; level: number }[] = []
    let inFence = false
    md.split('\n').forEach((line, i) => {
      if (/^\s*```/.test(line)) {
        inFence = !inFence
        return
      }
      if (inFence) return
      const m = /^(#{1,4})\s+(.+)$/.exec(line)
      if (m) out.push({ key: `h-${i}`, text: m[2].replace(/\*\*/g, '').trim(), level: m[1].length })
    })
    return out
  }, [md])

  // 切换相关知识点时把内容装进编辑区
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

  // 停止输入 0.35 秒后请求后端渲染预览
  useEffect(() => {
    if (!active) {
      setPreviewHtml('')
      return
    }
    let cancelled = false
    const timer = window.setTimeout(() => {
      api
        .renderMarkdown(md, active.template, title || '相关知识点预览')
        .then((res) => {
          if (!cancelled) setPreviewHtml(res.html)
        })
        .catch(() => {
          /* 渲染失败时保留上一次预览，不打断编辑 */
        })
    }, 350)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [md, title, active])

  // 从 AI 对话带入的主题
  useEffect(() => {
    if (!topicSeed) return
    setTopic(topicSeed.text)
    setScopeChoice('topic')
    setGenOpen(true)
  }, [topicSeed])

  // ---- 预览里定位文字并高亮：知识树「相关知识点」按钮 和 章节侧栏 共用 ----
  const previewFrameRef = useRef<HTMLIFrameElement>(null)
  const locateCandidatesRef = useRef<string[]>([])
  const locateTimerRef = useRef<number | null>(null)
  const locateDelayRef = useRef<number | null>(null)

  // 设置栏修改预览字号后，当前已经打开的相关知识点预览立即跟随缩放。
  useEffect(() => {
    applyReaderZoom(previewFrameRef.current?.contentDocument, appearance.readerFontSize)
  }, [appearance.readerFontSize, previewHtml])

  // 模块笔记按「所属标题 + 引用片段」就地分布到预览 iframe 中，每条笔记可单独收起 / 展开。
  useEffect(() => {
    const frameDoc = previewFrameRef.current?.contentDocument
    if (frameDoc) {
      applyTextbookNotes(
        frameDoc,
        moduleNotes,
        (id) => void removeModuleNote(id),
        (partKey) => openAsk('manual', '', partKey),
      )
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [previewHtml, moduleNotes])

  // 相关知识点预览 iframe 里划词：在选区下方弹「问 AI / 加笔记」小浮条（iframe 同源，可以直接读它的选区）
  const bindPreviewSelection = useCallback(() => {
    const iframe = previewFrameRef.current
    const fdoc = iframe?.contentDocument
    if (!iframe || !fdoc) return
    const onUp = () => {
      // 等浏览器把选区稳定下来
      window.setTimeout(() => {
        const fwin = fdoc.defaultView
        const sel = fwin?.getSelection()
        const text = sel ? sel.toString().replace(/\s+/g, ' ').trim() : ''
        if (!text) {
          setSelectionPop(null)
          return
        }
        let rect: DOMRect | null = null
        try {
          if (sel && sel.rangeCount > 0) rect = sel.getRangeAt(0).getBoundingClientRect()
        } catch {
          rect = null
        }
        if (!rect) {
          setSelectionPop(null)
          return
        }
        const fr = iframe.getBoundingClientRect()
        const x = Math.min(Math.max(8, fr.left + rect.left + rect.width / 2 - 62), Math.max(8, window.innerWidth - 140))
        const y = Math.min(Math.max(8, fr.top + rect.bottom + 8), Math.max(8, window.innerHeight - 48))
        setSelectionPop({ text: text.slice(0, 1000), x, y })
      }, 10)
    }
    const hide = () => setSelectionPop(null)
    fdoc.addEventListener('mouseup', onUp)
    fdoc.addEventListener('mousedown', hide)
    fdoc.addEventListener('scroll', hide, true)
  }, [])

  // 预览刷新 / 切到编辑视图时收起划词浮条
  useEffect(() => {
    setSelectionPop(null)
  }, [previewHtml, view])

  const stopLocateLoop = useCallback(() => {
    if (locateTimerRef.current !== null) {
      window.clearInterval(locateTimerRef.current)
      locateTimerRef.current = null
    }
    if (locateDelayRef.current !== null) {
      window.clearTimeout(locateDelayRef.current)
      locateDelayRef.current = null
    }
  }, [])

  const tryLocateInPreview = useCallback((): boolean => {
    const cands = locateCandidatesRef.current
    if (!cands.length) return false
    const fdoc = previewFrameRef.current?.contentDocument
    if (!fdoc || !fdoc.body) return false
    const norm = (s: string) => s.replace(/\s+/g, '')
    const SEL = 'h1,h2,h3,h4,p,li,blockquote,td,th'
    const els = Array.from(fdoc.querySelectorAll(SEL)) as HTMLElement[]
    let hit: HTMLElement | null = null
    // 优先找「不含子块的叶子块」且文字最短的命中元素（整段命中比只命中一句更精确）
    for (const cand of cands) {
      const kw = norm(cand)
      if (kw.length < 2) continue
      let best: HTMLElement | null = null
      let bestLen = Number.POSITIVE_INFINITY
      for (const el of els) {
        const txt = norm(el.textContent || '')
        if (!txt.includes(kw)) continue
        if (el.querySelector(SEL)) continue
        if (txt.length < bestLen) {
          best = el
          bestLen = txt.length
        }
      }
      if (best) {
        hit = best
        break
      }
    }
    // 兜底：允许命中带子块的容器（比如 li 里套了 p）
    if (!hit) {
      for (const cand of cands) {
        const kw = norm(cand)
        if (kw.length < 2) continue
        const el = els.find((e) => norm(e.textContent || '').includes(kw))
        if (el) {
          hit = el
          break
        }
      }
    }
    if (!hit) return false
    // 清掉上一次的临时高亮
    fdoc.querySelectorAll('[data-wl-hit]').forEach((el) => {
      const o = el as HTMLElement
      o.style.background = ''
      o.style.outline = ''
      o.style.borderRadius = ''
      el.removeAttribute('data-wl-hit')
    })
    hit.setAttribute('data-wl-hit', '1')
    hit.style.background = 'rgba(255,196,0,.5)'
    hit.style.outline = '2px solid #e8a33d'
    hit.style.borderRadius = '3px'
    // 直接用 iframe 自己的 window.scrollTo 算坐标，避免刚切回可见时 scrollIntoView 不生效
    const win = fdoc.defaultView
    const r = hit.getBoundingClientRect()
    if (win) {
      const viewH = win.innerHeight || fdoc.documentElement.clientHeight || 600
      const top =
        r.height > viewH * 0.9
          ? r.top + win.scrollY - 12
          : r.top + win.scrollY - Math.max(0, (viewH - r.height) / 2)
      try {
        win.scrollTo({ top: Math.max(0, top), behavior: 'smooth' })
      } catch {
        win.scrollTo(0, Math.max(0, top))
      }
    } else {
      hit.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' })
    }
    const target: HTMLElement = hit
    window.setTimeout(() => {
      if (target.hasAttribute('data-wl-hit')) {
        target.style.background = ''
        target.style.outline = ''
        target.style.borderRadius = ''
        target.removeAttribute('data-wl-hit')
      }
    }, 3200)
    locateCandidatesRef.current = []
    return true
  }, [])

  // 轮询重试直到找到并滚动（等预览渲染防抖 0.35s + iframe 重载 + 面板切回可见），最多约 5 秒
  const startLocate = useCallback(
    (
      cands: string[],
      failMessage = '相关知识点里没找到这段内容（可能这一节还没写进相关知识点）',
      delayMs = 0,
    ) => {
      stopLocateLoop()
      locateCandidatesRef.current = cands.map((c) => c.trim()).filter(Boolean)
      if (!locateCandidatesRef.current.length) return
      const begin = () => {
        if (!locateCandidatesRef.current.length) return
        let tries = 0
        locateTimerRef.current = window.setInterval(() => {
          tries += 1
          if (tryLocateInPreview()) {
            stopLocateLoop()
            return
          }
          if (tries >= 25) {
            stopLocateLoop()
            if (locateCandidatesRef.current.length) {
              locateCandidatesRef.current = []
              toast.push(failMessage, 'err')
            }
          }
        }, 200)
      }
      if (delayMs > 0) {
        locateDelayRef.current = window.setTimeout(() => {
          locateDelayRef.current = null
          begin()
        }, delayMs)
      } else {
        begin()
      }
    },
    [stopLocateLoop, tryLocateInPreview, toast],
  )

  // 组件卸载时清掉定位定时器
  useEffect(() => stopLocateLoop, [stopLocateLoop])

  // 生成相关知识点定位候选词：命中整段 → 命中句子 → 关键词 → 小节标题兜底
  const runLocateSeed = useCallback(
    (seed: LocateSeed, delayMs: number) => {
      setView('preview')
      const cands: string[] = []
      const add = (s?: string) => {
        const v = (s || '').replace(/\s+/g, ' ').trim()
        if (v && !cands.includes(v)) cands.push(v)
      }
      add(seed.entity_text)
      add(seed.match_text)
      add(seed.snippet)
      for (const c of keywordCandidates(seed.match_text || seed.snippet || seed.entity_text || '')) add(c)
      const heading = seed.heading || (seed.section ? seed.section.split(' › ').pop() || '' : '')
      add(heading)
      startLocate(cands, '相关知识点里没找到对应的这段内容（可能相关知识点刚改过或改写了说法）', delayMs)
    },
    [startLocate],
  )

  const pendingLocateRef = useRef<LocateSeed | null>(null)

  useEffect(() => {
    if (!locateSeed?.seq) return
    if (!textbooks.length) {
      if (!listQ.isLoading) toast.push('还没有相关知识点可以定位：先在「相关知识点」里生成一份', 'err')
      return
    }
    const targetId = locateSeed.textbook_id
    if (targetId && active?.id !== targetId) {
      if (textbooks.some((t) => t.id === targetId)) {
        // 命中在另一份相关知识点里：先切过去，等 active 变更后再定位
        pendingLocateRef.current = locateSeed
        let cancelled = false
        void flushDraft().then((ok) => {
          if (cancelled) return
          if (ok) setActiveId(targetId)
          else pendingLocateRef.current = null
        })
        return () => {
          cancelled = true
        }
      }
    }
    if (!active) return
    runLocateSeed(locateSeed, 450)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [locateSeed?.seq])

  // 切换相关知识点后把挂起的定位请求执行掉（多等一会儿，让新相关知识点预览渲染完）
  useEffect(() => {
    const pend = pendingLocateRef.current
    if (!pend) return
    if (active?.id !== pend.textbook_id) return
    pendingLocateRef.current = null
    runLocateSeed(pend, 700)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active?.id])

  // 点「章节定位」侧栏里的标题：切回预览视图，滚到对应标题并高亮
  function locateHeading(text: string) {
    setView('preview')
    const clean = text.replace(/\s+/g, ' ').trim()
    if (!clean) return
    const cands: string[] = []
    const noNum = clean.replace(/^(第[一二三四五六七八九十百0-9]+[章节讲部分]|知识点\s*\d+[：:]?|\d+[.、])\s*/, '').trim()
    if (noNum && noNum !== clean) cands.push(noNum)
    cands.push(clean)
    if (clean.length > 10) cands.push(clean.slice(0, 10))
    startLocate(cands, '预览里没找到这个标题（可能预览还没渲染完，稍后再点一次）')
  }

  // 其它面板（知识树 / 流程图 / AI 对话）发来的「插入相关知识点笔记」请求
  useEffect(() => {
    if (!noteSeed?.seq || noteSeed.seq === lastNoteSeqRef.current) return
    lastNoteSeqRef.current = noteSeed.seq
    const ok = addNoteToTextbook(noteSeed.quote, noteSeed.content, '已把笔记插入相关知识点（停笔自动保存）')
    onNoteSeedHandled?.(noteSeed.seq, ok)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [noteSeed?.seq])

  async function flushDraft(): Promise<boolean> {
    try {
      await save({ silent: true })
      return true
    } catch {
      return false
    }
  }

  async function switchTextbook(id: number) {
    if (id === active?.id) return
    if (!(await flushDraft())) return
    setActiveId(id)
  }

  async function handleGenerate() {
    if (generating) return
    const body: TeachingReqBody = {
      source: scope,
      template: 'biology',
      doc_id: doc.id,
      options: { max_words: 2500, with_diagrams: false },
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
      const res = await api.generateTeaching(body)
      // 先把本地编辑区切到新相关知识点，再刷新列表
      loadedRef.current = res.textbook.id
      setActiveId(res.textbook.id)
      setTitle(res.textbook.title)
      setMd(res.textbook.markdown)
      resetDraft()
      setGenOpen(false)
      await qc.invalidateQueries({ queryKey: ['textbooks', doc.id] })
      toast.push('相关知识点生成完成，可以直接在左边编辑', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '生成失败', 'err')
    } finally {
      setGenerating(false)
    }
  }

  async function handleNewBlank() {
    try {
      if (!(await flushDraft())) return
      const tb = await api.createTextbook({
        title: '新相关知识点',
        markdown: '# 第1章 标题\n\n## 第1节 小节\n\n### 知识点1：名称\n\n在这里写正文。\n\n> 图1-1 图注\n\n### 本节小结\n\n- 要点一\n',
        doc_id: doc.id,
      })
      await qc.invalidateQueries({ queryKey: ['textbooks', doc.id] })
      setActiveId(tb.id)
      toast.push('已新建空白相关知识点', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '新建失败', 'err')
    }
  }

  async function handleDelete() {
    if (!active) return
    if (!window.confirm(`删除相关知识点「${active.title}」？删除后不可恢复。`)) return
    if (!(await flushDraft())) return
    try {
      await api.deleteTextbook(active.id)
      loadedRef.current = null
      setActiveId(null)
      resetDraft()
      await qc.invalidateQueries({ queryKey: ['textbooks', doc.id] })
      toast.push('已删除相关知识点', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '删除失败', 'err')
    }
  }

  // 导出文件：先让后端生成并拿到下载地址，再尽量用「另存为」对话框让用户选保存位置（不支持的环境回退成普通下载）
  async function handleExport(kind: 'html' | 'md') {
    if (!active || exporting) return
    setExporting(kind)
    try {
      if (dirty) await save({ silent: true })
      const out = await api.exportTextbook(active.id, kind)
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
        win.location.href = `/api/textbooks/${active.id}/print?autoprint=1`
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
            onChange={(e) => void switchTextbook(Number(e.target.value))}
            className="h-8 max-w-[44vw] truncate rounded-md border border-neutral-700 bg-neutral-900 px-2 text-xs text-neutral-200 outline-none focus:border-brand-400/60 md:max-w-[220px]"
            title="切换相关知识点"
          >
            {textbooks.map((t) => (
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
          <Btn onClick={() => openAsk('manual', '')}>加笔记</Btn>
          <div className="relative">
            <Btn onClick={() => setExportMenu((v) => !v)} disabled={exporting !== null}>
              {exporting ? '导出中…' : '导出 ▾'}
            </Btn>
            {exportMenu && (
              <>
                {/* 点菜单外面关闭 */}
                <div className="fixed inset-0 z-30" onClick={() => setExportMenu(false)} />
                <div className="absolute left-0 top-full z-40 mt-1 w-64 overflow-hidden rounded-lg border border-neutral-700 bg-neutral-900 py-1 shadow-2xl shadow-black/50">
                  <MenuItem
                    onClick={() => {
                      setExportMenu(false)
                      void handleExport('html')
                    }}
                  >
                    <div>保存为 HTML 文件（.html）</div>
                    <div className="text-[11px] text-neutral-500">带相关知识点排版样式，双击就能看</div>
                  </MenuItem>
                  <MenuItem
                    onClick={() => {
                      setExportMenu(false)
                      void handleExport('md')
                    }}
                  >
                    <div>保存为 Markdown 文件（.md）</div>
                    <div className="text-[11px] text-neutral-500">纯文本源码，方便再加工</div>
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
                <div className="mb-2 text-sm text-neutral-300">这份文档还没有相关知识点。选一个范围，让 AI 生成结构清晰、通俗易懂的学习内容。</div>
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
              {generating ? '生成中…' : active ? '开始生成（会新建一份相关知识点）' : '开始生成'}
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
              正在调用 {activeProvider ? `${activeProvider.name}（${activeProvider.model}）` : 'AI'} 生成（通常 30~120 秒，请不要关页面）…
            </div>
          )}
          {!generating && (
            <div className="mt-1.5 text-[11px] text-neutral-600">
              骨架固定为：章 → 节 → 知识点 → 正文 → 图注 → 本节小结。
              {providers.length === 0
                ? '还没有配置 AI：回到资料库，在设置栏打开「AI 服务设置」添加提供商并填 Key（或继续用 backend/.env 的 DEEPSEEK_API_KEY）。'
                : '生成会新建一份相关知识点，不会覆盖已有内容。'}
            </div>
          )}
        </div>
      )}

      {listQ.isLoading && <div className="p-6 text-center text-sm text-neutral-500">加载中…</div>}

      {listQ.error && (
        <div className="p-4 text-sm text-rose-300">
          {listQ.error instanceof Error ? listQ.error.message : '加载相关知识点失败'}
        </div>
      )}

      {/* 成品预览（默认整屏宽，编辑时隐藏但保持挂载，点「完成」回来就是最新的） */}
      {active && (
        <div className="min-h-0 flex-1">
          <div className={cls('relative flex h-full min-h-0', view === 'edit' && 'hidden')}>
            {/* 章节定位侧栏（桌面端内嵌在左侧；手机端展开时浮在预览上） */}
            {outline.length > 0 && tocOpen && (
              <div
                className={cls(
                  'flex shrink-0 flex-col border-r border-neutral-800 bg-neutral-900/95',
                  isMobile ? 'absolute inset-y-0 left-0 z-20 w-56 shadow-2xl shadow-black/60' : 'w-52',
                )}
              >
                <div className="flex h-8 shrink-0 items-center justify-between border-b border-neutral-800 px-2 text-[11px] text-neutral-500">
                  <span>章节定位（{outline.length}）</span>
                  <button
                    type="button"
                    onClick={() => setTocOpen(false)}
                    className="rounded px-1 text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-200"
                  >
                    收起
                  </button>
                </div>
                <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
                  {outline.map((it) => (
                    <button
                      key={it.key}
                      type="button"
                      onClick={() => locateHeading(it.text)}
                      title={it.text}
                      style={{ paddingLeft: 6 + Math.min(it.level - 1, 3) * 10 }}
                      className="block w-full truncate rounded px-1.5 py-1 text-left text-xs text-neutral-300 transition-colors hover:bg-neutral-800 hover:text-brand-200"
                    >
                      {it.text}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {outline.length > 0 && !tocOpen && (
              <button
                type="button"
                onClick={() => setTocOpen(true)}
                className="absolute left-2 top-2 z-10 rounded-md bg-neutral-900/90 px-2 py-1 text-[11px] text-neutral-200 ring-1 ring-neutral-700 transition-colors hover:bg-neutral-800"
              >
                章节定位
              </button>
            )}
            <div className="relative min-h-0 min-w-0 flex-1">
              <iframe
                ref={previewFrameRef}
                title="相关知识点预览"
                srcDoc={previewHtml}
                onLoad={() => {
                  applyReaderZoom(previewFrameRef.current?.contentDocument, appearance.readerFontSize)
                  const frameDoc = previewFrameRef.current?.contentDocument
                  if (frameDoc) {
                    applyTextbookNotes(
                      frameDoc,
                      moduleNotes,
                      (id) => void removeModuleNote(id),
                      (partKey) => openAsk('manual', '', partKey),
                    )
                  }
                  // 绑定划词监听（选区浮条：问 AI / 加笔记）
                  bindPreviewSelection()
                  // 预览 iframe 刷新完成后，如果还有挂起的定位请求（从知识树点「相关知识点」或点章节侧栏），马上试一次
                  tryLocateInPreview()
                }}
                className="h-full w-full border-0 bg-[#f1efe9]"
              />
            </div>
          </div>

          {/* 编辑视图：标题 + Markdown 全文，整屏宽 */}
          {view === 'edit' && (
            <div className="flex h-full min-h-0 flex-col">
              <div className="flex h-9 shrink-0 items-center justify-between gap-2 border-b border-neutral-800 bg-neutral-900/50 px-3 text-[11px] text-neutral-500">
                <span>编辑 Markdown · 停笔 0.9 秒自动保存，预览随之更新</span>
                <button
                  type="button"
                  onClick={() => setView('preview')}
                  className="rounded px-2 py-0.5 text-[11px] text-brand-200 transition-colors hover:bg-neutral-800"
                >
                  完成，回到预览
                </button>
              </div>
              <input
                value={title}
                onChange={(e) => {
                  setTitle(e.target.value)
                  markEdited()
                }}
                placeholder="相关知识点标题"
                className="h-11 w-full shrink-0 border-b border-neutral-800 bg-neutral-950 px-4 text-[15px] font-medium text-neutral-100 outline-none placeholder:text-neutral-600"
              />
              <textarea
                value={md}
                onChange={(e) => {
                  setMd(e.target.value)
                  markEdited()
                }}
                spellCheck={false}
                placeholder="在这里写 / 改相关知识点 Markdown：# 章、## 节、### 知识点、> 图注、### 本节小结"
                className="min-h-0 w-full flex-1 resize-none bg-neutral-950 px-4 py-3 font-mono text-[13px] leading-6 text-neutral-100 outline-none placeholder:text-neutral-600"
              />
            </div>
          )}
        </div>
      )}

      {/* 相关知识点预览里划词后的浮动小按钮 */}
      {selectionPop && view === 'preview' && active && (
        <div
          className="fixed z-40 flex items-center gap-1 rounded-lg border border-neutral-700 bg-neutral-900/95 px-1.5 py-1 shadow-xl shadow-black/50"
          style={{ left: selectionPop.x, top: selectionPop.y }}
        >
          <button
            type="button"
            onClick={() => openAsk('ask', selectionPop.text)}
            className="rounded-md bg-action-500 px-2 py-1 text-[11px] font-medium text-on-action transition-colors hover:bg-action-400"
          >
            问 AI
          </button>
          <button
            type="button"
            onClick={() => openAsk('manual', selectionPop.text)}
            className="rounded-md bg-neutral-800 px-2 py-1 text-[11px] text-neutral-200 transition-colors hover:bg-neutral-700"
          >
            加笔记
          </button>
        </div>
      )}

      <AskNoteDialog
        open={!!askDialog}
        mode={askDialog?.mode ?? 'manual'}
        quote={askDialog?.quote ?? ''}
        originLabel="相关知识点"
        parts={noteParts}
        initialPartKey={askDialog?.partKey}
        insertHereLabel="加入相关知识点笔记"
        onInsertHere={insertModuleNote}
        onClose={() => setAskDialog(null)}
      />

      <GenRequirementDialog
        open={reqOpen}
        kind="textbook"
        codeDoc={doc.doc_type === 'code'}
        value={requirement}
        onClose={() => setReqOpen(false)}
        onSave={(v) => {
          setRequirement(v)
          saveGenRequirement(doc.id, 'textbook', v)
          toast.push(v ? '已保存自定义相关知识点要求' : '已恢复默认相关知识点要求', 'ok')
        }}
      />
    </div>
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
