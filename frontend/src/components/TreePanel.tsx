import { useEffect, useMemo, useState } from 'react'
import type { TreeNode } from '../api/types'
import { ANCHOR_BADGE } from '../api/types'
import { cls } from '../lib/cls'

interface Props {
  nodes: TreeNode[]
  selectedId: number | null
  onSelect: (node: TreeNode) => void
  loading?: boolean
  /** 点击侧栏头部「收起」时通知父组件把整个侧栏隐藏（与相关知识点章节定位一致） */
  onCollapse?: () => void
}

function collectIds(nodes: TreeNode[], onlyWithChildren: boolean): number[] {
  const out: number[] = []
  const walk = (list: TreeNode[]) => {
    for (const n of list) {
      if (!onlyWithChildren || n.children.length > 0) out.push(n.id)
      if (n.children.length) walk(n.children)
    }
  }
  walk(nodes)
  return out
}

// 节点内容摘要：去掉开头重复的标题行、压缩空白，截取前 70 字
function snippetOf(node: TreeNode): string {
  const raw = (node.content || '').trim()
  if (!raw) return ''
  const title = (node.title || '').trim()
  let rest = raw.startsWith(title) ? raw.slice(title.length) : raw
  rest = rest.replace(/^[\s:：\-—]+/, '').replace(/\s+/g, ' ').trim()
  if (!rest) return ''
  return rest.length > 70 ? `${rest.slice(0, 70)}…` : rest
}

export default function TreePanel({ nodes, selectedId, onSelect, loading, onCollapse }: Props) {
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set())

  // 默认全部展开，点「展开全部 / 收起全部」再手动调整
  useEffect(() => {
    setCollapsed(new Set())
  }, [nodes])

  const allCollapsible = useMemo(() => collectIds(nodes, true), [nodes])

  function toggle(id: number) {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-9 shrink-0 items-center justify-between gap-1 border-b border-neutral-800 px-2.5 text-xs text-neutral-500">
        <span className="min-w-0 truncate">原文目录 · {countNodes(nodes)} 个节点</span>
        <div className="flex shrink-0 items-center gap-0.5">
          <button
            type="button"
            onClick={() => setCollapsed(new Set())}
            className="rounded px-1 py-0.5 transition-colors hover:bg-neutral-800 hover:text-neutral-200"
          >
            展开全部
          </button>
          <button
            type="button"
            onClick={() => setCollapsed(new Set(allCollapsible))}
            className="rounded px-1 py-0.5 transition-colors hover:bg-neutral-800 hover:text-neutral-200"
          >
            收起全部
          </button>
          {onCollapse && (
            <button
              type="button"
              onClick={onCollapse}
              title="收起侧栏（完全隐藏，点预览左上角「目录」再打开）"
              className="rounded px-1.5 py-0.5 text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
            >
              «
            </button>
          )}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-1.5 py-2">
        {loading && <div className="px-2 py-4 text-sm text-neutral-500">加载中…</div>}
        {!loading && nodes.length === 0 && (
          <div className="px-2 py-4 text-sm text-neutral-500">这份文档没有解析出节点。</div>
        )}
        {nodes.map((n) => (
          <TreeItem
            key={n.id}
            node={n}
            depth={0}
            collapsed={collapsed}
            selectedId={selectedId}
            onSelect={onSelect}
            onToggle={toggle}
          />
        ))}
      </div>
    </div>
  )
}

function countNodes(nodes: TreeNode[]): number {
  let c = 0
  for (const n of nodes) c += 1 + countNodes(n.children)
  return c
}

interface ItemProps {
  node: TreeNode
  depth: number
  collapsed: Set<number>
  selectedId: number | null
  onSelect: (node: TreeNode) => void
  onToggle: (id: number) => void
}

function TreeItem({ node, depth, collapsed, selectedId, onSelect, onToggle }: ItemProps) {
  const hasChildren = node.children.length > 0
  const open = hasChildren && !collapsed.has(node.id)
  const selected = selectedId === node.id
  const badge = ANCHOR_BADGE[node.anchor_type] ?? '记'
  const snippet = snippetOf(node)

  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        onClick={() => onSelect(node)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            onSelect(node)
          }
        }}
        style={{ paddingLeft: 6 + depth * 14 }}
        className={cls(
          'flex w-full cursor-pointer items-start gap-1 rounded-md py-1.5 pr-1.5 text-left text-[13px] leading-snug transition-colors',
          selected ? 'bg-brand-500/15 text-brand-200' : 'text-neutral-300 hover:bg-neutral-800/70',
        )}
      >
        {hasChildren ? (
          <span
            role="button"
            onClick={(e) => {
              e.stopPropagation()
              onToggle(node.id)
            }}
            className="mt-[1px] grid h-4 w-4 shrink-0 place-items-center rounded text-[10px] text-neutral-500 hover:bg-neutral-700 hover:text-neutral-100"
          >
            {open ? '▾' : '▸'}
          </span>
        ) : (
          <span className="mt-[1px] h-4 w-4 shrink-0" />
        )}
        <span className="min-w-0 flex-1">
          <span className="block break-words">{node.title}</span>
          {snippet && (
            <span className="mt-0.5 block truncate text-[11px] leading-4 text-neutral-500" title={snippet}>
              {snippet}
            </span>
          )}
        </span>
        <span
          title={node.source === 'manual' ? '手工节点' : '解析生成'}
          className="mt-[1px] shrink-0 rounded px-1 text-[10px] leading-4 text-neutral-500 ring-1 ring-neutral-700"
        >
          {badge}
        </span>
      </div>
      {open && (
        <div>
          {node.children.map((c) => (
            <TreeItem
              key={c.id}
              node={c}
              depth={depth + 1}
              collapsed={collapsed}
              selectedId={selectedId}
              onSelect={onSelect}
              onToggle={onToggle}
            />
          ))}
        </div>
      )}
    </div>
  )
}
