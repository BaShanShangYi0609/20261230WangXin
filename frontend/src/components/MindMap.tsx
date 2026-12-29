import { Fragment, useMemo } from 'react'
import type { DocLinkHit, NodeLinks, NoteOut, TextbookLinkHit } from '../api/types'
import { cls } from '../lib/cls'

export interface MdTreeNode {
  id: string
  text: string
  children: MdTreeNode[]
}

// 把知识树的 Markdown（# 标题 + 多层 - 列表，两个空格缩进）解析成树结构
export function parseMarkdownTree(markdown: string): MdTreeNode {
  const lines = (markdown || '').replace(/\r\n?/g, '\n').split('\n')
  let title = ''
  let inFence = false
  const items: { indent: number; text: string }[] = []

  for (const raw of lines) {
    const line = raw.replace(/\t/g, '  ')
    if (/^\s*```/.test(line)) {
      inFence = !inFence
      continue
    }
    if (inFence) continue
    const h = /^\s*#\s+(.+)$/.exec(line)
    if (h && !title) {
      title = h[1].trim()
      continue
    }
    const m = /^(\s*)(?:[-*+]|\d+[.)])\s+(.+)$/.exec(line)
    if (m) {
      items.push({ indent: m[1].length, text: m[2].trim() })
    }
  }

  let seq = 0
  const root: MdTreeNode = { id: 'n0', text: title || '知识树', children: [] }
  const stack: { indent: number; node: MdTreeNode }[] = [{ indent: -1, node: root }]
  for (const it of items) {
    const node: MdTreeNode = { id: `n${++seq}`, text: it.text, children: [] }
    while (stack.length > 1 && stack[stack.length - 1].indent >= it.indent) stack.pop()
    stack[stack.length - 1].node.children.push(node)
    stack.push({ indent: it.indent, node })
  }
  return root
}

// 按前序遍历拍平，id 顺序与后端 parse_tree_nodes 一致
export function flattenTree(root: MdTreeNode): MdTreeNode[] {
  const out: MdTreeNode[] = []
  const walk = (n: MdTreeNode) => {
    out.push(n)
    n.children.forEach(walk)
  }
  walk(root)
  return out
}

// 纯分类标签（核心本质 / 底层逻辑…）：不挂「原文 / 相关知识点」按钮
const GENERIC_LABELS = new Set(
  [
    '核心概念',
    '核心本质',
    '主要维度',
    '关键细节',
    '延伸应用',
    '底层逻辑运作机制',
    '底层逻辑',
    '运作机制',
    '易混淆点认知误区',
    '易混淆点',
    '认知误区',
    '实际应用场景',
    '应用场景',
    '实际应用',
    '定义',
    '概念',
    '作用',
    '特点',
    '分类',
    '举例',
    '例子',
    '总结',
    '知识点',
    '核心',
    '延伸',
  ].map((s) => s.toLowerCase()),
)

function isGenericLabel(text: string): boolean {
  const t = text
    .replace(/\*\*/g, '')
    .replace(/`/g, '')
    .replace(/[\s·•\-—_/／：:]+/g, '')
    .toLowerCase()
  return !t || GENERIC_LABELS.has(t)
}

// 行内渲染：**重点** → 蓝绿色加粗（仿思维导图里用彩色突出关键词）
function renderInline(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g)
  return parts.map((p, i) => {
    if (p.startsWith('**') && p.endsWith('**') && p.length > 4) {
      return (
        <strong key={i} className="mm-strong">
          {p.slice(2, -2)}
        </strong>
      )
    }
    return <Fragment key={i}>{p.replace(/\*\*/g, '')}</Fragment>
  })
}

interface Props {
  root: MdTreeNode
  links?: Record<string, NodeLinks>
  linksLoading?: boolean
  selectedId?: string | null
  onSelect?: (node: MdTreeNode) => void
  onLocateDoc: (node: MdTreeNode, hit: DocLinkHit) => void
  onLocateTextbook: (node: MdTreeNode, hit: TextbookLinkHit) => void
  notesByPart?: Record<string, NoteOut[]>
  onAddNote?: (node: MdTreeNode) => void
  onDeleteNote?: (noteId: number) => void
}

// 横向思维导图式树：左根右枝；点节点可在右侧看「原文 / 相关知识点」对应的全部位置，节点旁按钮直接跳最相关的一处
export default function MindMap({
  root,
  links,
  linksLoading,
  selectedId,
  onSelect,
  onLocateDoc,
  onLocateTextbook,
  notesByPart,
  onAddNote,
  onDeleteNote,
}: Props) {
  // 防一下极端深/宽导致渲染卡顿：最多展示 1500 个节点
  const nodes = useMemo(() => {
    let n = 0
    const walk = (x: MdTreeNode) => {
      n += 1
      if (n > 1500) return
      x.children.forEach(walk)
    }
    walk(root)
    return n
  }, [root])

  return (
    <div className="mm-tree" data-nodes={nodes}>
      <NodeView
        node={root}
        depth={0}
        links={links}
        linksLoading={linksLoading}
        selectedId={selectedId}
        onSelect={onSelect}
        onLocateDoc={onLocateDoc}
        onLocateTextbook={onLocateTextbook}
        notesByPart={notesByPart}
        onAddNote={onAddNote}
        onDeleteNote={onDeleteNote}
      />
    </div>
  )
}

function NodeView({
  node,
  depth,
  links,
  linksLoading,
  selectedId,
  onSelect,
  onLocateDoc,
  onLocateTextbook,
  notesByPart,
  onAddNote,
  onDeleteNote,
}: {
  node: MdTreeNode
  depth: number
  links?: Record<string, NodeLinks>
  linksLoading?: boolean
  selectedId?: string | null
  onSelect?: (node: MdTreeNode) => void
} & Pick<Props, 'onLocateDoc' | 'onLocateTextbook' | 'notesByPart' | 'onAddNote' | 'onDeleteNote'>) {
  const plain = node.text.replace(/\*\*/g, '').replace(/`/g, '').trim()
  const isRoot = depth === 0
  const selected = selectedId === node.id
  const link = links?.[node.id]
  const linkData = link && !link.skipped ? link : undefined
  const docHits = linkData?.doc_hits ?? []
  const tbHits = linkData?.textbook_hits ?? []
  const generic = isGenericLabel(plain)
  const waiting = !!linksLoading && !link
  const notes = notesByPart?.[node.id] || []
  return (
    <div className={cls('mm-row', isRoot && 'mm-row-root')}>
      <div
        role="button"
        tabIndex={0}
        onClick={() => onSelect?.(node)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            onSelect?.(node)
          }
        }}
        title={isRoot ? '知识树标题' : '点一下查看这个知识点对应的原文 / 相关知识点位置'}
        className={cls(
          'mm-label',
          isRoot ? 'mm-root' : depth === 1 ? 'mm-l1' : 'mm-deep',
          !isRoot && 'mm-clickable',
          selected && 'mm-selected',
        )}
      >
        {renderInline(node.text)}
      </div>
      {!isRoot && plain && !generic && (
        <span className="mm-actions">
          <button
            type="button"
            disabled={waiting || docHits.length === 0}
            className={cls(docHits.length > 0 ? 'mm-act-hit' : 'mm-act-empty')}
            onClick={() => docHits[0] && onLocateDoc(node, docHits[0])}
            title={
              waiting
                ? '正在匹配原文位置…'
                : docHits.length > 0
                  ? `${docHits.length} 处匹配：${docHits[0].section || docHits[0].snippet}（点一下跳过去，点节点看全部）`
                  : '原文里没找到对应内容（点节点看匹配详情）'
            }
          >
            原文{waiting ? '' : docHits.length > 0 ? `·${docHits.length}` : ''}
          </button>
          <button
            type="button"
            disabled={waiting || tbHits.length === 0}
            className={cls(tbHits.length > 0 ? 'mm-act-hit' : 'mm-act-empty')}
            onClick={() => tbHits[0] && onLocateTextbook(node, tbHits[0])}
            title={
              waiting
                ? '正在匹配相关知识点位置…'
                : tbHits.length > 0
                  ? `${tbHits.length} 处匹配：${tbHits[0].section || tbHits[0].snippet}（点一下跳过去，点节点看全部）`
                  : '相关知识点里没找到对应内容（点节点看匹配详情）'
            }
          >
            相关知识点{waiting ? '' : tbHits.length > 0 ? `·${tbHits.length}` : ''}
          </button>
          {onAddNote && (
            <button type="button" onClick={() => onAddNote(node)} title="给这个知识点加笔记">
              记
            </button>
          )}
        </span>
      )}
      {notes.length > 0 && (
        <details className="mm-part-notes">
          <summary title="这一部分的笔记，点击收起 / 展开">笔记 {notes.length}</summary>
          <div className="mm-part-notes-body">
            {notes.map((note) => (
              <div key={note.id} className="mm-note-card">
                <div className="mm-note-content">✎ {note.content}</div>
                {onDeleteNote && (
                  <button type="button" onClick={() => onDeleteNote(note.id)} className="mm-note-del">
                    删除
                  </button>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
      {node.children.length > 0 && (
        <div className="mm-children">
          {node.children.map((c) => (
            <div className="mm-child" key={c.id}>
              <NodeView
                node={c}
                depth={depth + 1}
                links={links}
                linksLoading={linksLoading}
                selectedId={selectedId}
                onSelect={onSelect}
                onLocateDoc={onLocateDoc}
                onLocateTextbook={onLocateTextbook}
                notesByPart={notesByPart}
                onAddNote={onAddNote}
                onDeleteNote={onDeleteNote}
              />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
