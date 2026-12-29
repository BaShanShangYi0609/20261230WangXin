// 把各模块内容拆成可选的「所属部分」，用于模块笔记归属与就地定位。
export interface NotePart {
  key: string
  title: string
  /** 用于在渲染后的 SVG 中定位元素的纯文字 */
  alias?: string
}

export function plainNoteText(text: string): string {
  return (text || '')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/<[^>]+>/g, '')
    .replace(/\*\*|__|~~|`/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

/** 相关知识点 / Markdown 的「部分」：按顺序的标题。key 用标题序号，正文重排后仍可映射到第 N 个标题。 */
export function textbookNoteParts(markdown: string): NotePart[] {
  const parts: NotePart[] = []
  let inFence = false
  let headingIndex = 0
  for (const raw of (markdown || '').replace(/\r\n?/g, '\n').split('\n')) {
    const line = raw.trim()
    if (/^```/.test(line)) {
      inFence = !inFence
      continue
    }
    if (inFence) continue
    const m = /^(#{1,6})\s+(.+)$/.exec(line)
    if (!m) continue
    const title = plainNoteText(m[2])
    if (!title) continue
    parts.push({ key: `heading:${headingIndex++}`, title })
  }
  return parts.length ? parts : [{ key: 'whole', title: '整篇相关知识点' }]
}

/** 某段选区在 Markdown 中最近的标题，作为添加笔记时的默认所属部分。 */
export function nearestTextbookPart(markdown: string, quote: string): string {
  const parts = textbookNoteParts(markdown)
  const q = (quote || '').trim()
  if (!q || parts.length === 1) return parts[0]?.key || 'whole'
  const lines = (markdown || '').replace(/\r\n?/g, '\n').split('\n')
  let inFence = false
  let headingIndex = -1
  let found = -1
  for (const raw of lines) {
    const line = raw.trim()
    if (/^```/.test(line)) inFence = !inFence
    if (!inFence && /^#{1,6}\s+/.test(line) && plainNoteText(line.replace(/^#{1,6}\s+/, ''))) headingIndex += 1
    const local = q.replace(/\*\*/g, '').split('\n')[0].trim()
    if (found < 0 && local && plainNoteText(raw).includes(plainNoteText(local))) found = headingIndex
  }
  if (found < 0) return parts[0].key
  return `heading:${Math.max(0, Math.min(found, parts.length - 1))}`
}

/** 从 Mermaid 源码提取「部分」：流程图节点、时序图参与方和每一步消息。 */
export function diagramNoteParts(source: string, kind: 'flowchart' | 'sequence'): NotePart[] {
  const text = (source || '').trim()
  if (!text) return []
  if (kind === 'sequence') return sequenceParts(text)
  return flowchartParts(text)
}

function cleanLabel(raw: string): string {
  return plainNoteText(raw.replace(/^\s*["']|["']\s*$/g, '').replace(/<br\s*\/?>/gi, ' '))
}

function flowchartParts(source: string): NotePart[] {
  const labels = new Map<string, string>()
  const shapeRe =
    /([A-Za-z_][\w-]*)\s*(?:\[\s*"([^"]*)"\s*\]|\[\s*([^\]]+?)\s*\]|\{\s*"([^"]*)"\s*\}|\{\s*([^}]+?)\s*\}|\(\s*"([^"]*)"\s*\)|\(\s*([^)]+?)\s*\))/g
  let m: RegExpExecArray | null
  while ((m = shapeRe.exec(source))) {
    const label = cleanLabel(m[2] || m[3] || m[4] || m[5] || m[6] || m[7] || m[1])
    if (label && !labels.has(m[1])) labels.set(m[1], label)
  }
  const reserved = new Set([
    'flowchart', 'graph', 'subgraph', 'end', 'direction', 'TD', 'TB', 'BT', 'RL', 'LR',
    'classDef', 'class', 'style', 'linkStyle', 'click', 'call', 'href', 'default', 'node',
  ])
  // 去掉带形状的文字和引号内容，避免把标签里的英文词当节点 id。
  const ordered: string[] = []
  const seen = new Set<string>()
  for (const rawLine of source.split('\n')) {
    const s = rawLine.trim()
    if (!s || s.startsWith('%%') || /^(flowchart|graph|subgraph|end|direction|classDef|class\b|style\b|linkStyle|click\b)/.test(s)) continue
    const maskedLine = s
      .replace(/"[^"]*"/g, '""')
      .replace(/\[[^\]]*\]|\{[^}]*\}|\([^)]*\)/g, ' ')
      .replace(/\|[^|]*\|/g, ' ')
    for (const tok of maskedLine.match(/[A-Za-z_][\w-]*/g) || []) {
      if (!reserved.has(tok) && !seen.has(tok)) {
        seen.add(tok)
        ordered.push(tok)
      }
    }
  }
  for (const id of labels.keys()) if (!seen.has(id)) ordered.push(id)
  const parts = ordered.map((id) => ({ key: `node:${id}`, title: labels.get(id) || id, alias: labels.get(id) || id }))
  return parts.length ? parts : [{ key: 'diagram', title: '整张流程图' }]
}

function sequenceParts(source: string): NotePart[] {
  const labels = new Map<string, string>()
  const addParticipant = (id: string, label?: string) => {
    if (!id) return
    const title = cleanLabel((label || '').replace(/^["']|["']$/g, '').trim()) || id
    if (!labels.has(id)) labels.set(id, title)
  }
  for (const line of source.split('\n')) {
    const s = line.trim()
    const p = /^(?:participant|actor)\s+([\w.-]+)(?:\s+as\s+(.+))?$/.exec(s)
    if (p) addParticipant(p[1], p[2] || p[1])
  }
  const messages: NotePart[] = []
  let step = 0
  for (const line of source.split('\n')) {
    const s = line.trim()
    if (!s || s.startsWith('%%') || /^(sequenceDiagram|autonumber|Note\b|loop\b|alt\b|else\b|opt\b|end\b|par\b|and\b|critical\b|break\b|rect\b|box\b)/i.test(s)) continue
    const m = /^([\w.-]+)\s*(?:--?>>?|--?x|--?\))\s*([\w.-]+)\s*:\s*(.*)$/.exec(s)
    if (!m) continue
    addParticipant(m[1], m[1])
    addParticipant(m[2], m[2])
    step += 1
    const textLabel = cleanLabel(m[3])
    messages.push({ key: `step:${step}`, title: `第${step}步：${m[1]} → ${m[2]}${textLabel ? ` · ${textLabel}` : ''}`, alias: textLabel })
  }
  const participants = [...labels.entries()].map(([id, title]) => ({ key: `participant:${id}`, title: `参与方：${title}`, alias: title }))
  const parts = [...participants, ...messages]
  return parts.length ? parts : [{ key: 'diagram', title: '整张时序图' }]
}
