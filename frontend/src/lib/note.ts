// 笔记工具：相关知识点笔记直接内联在 Markdown 里（<span class="wl-note">），
// 样式（浅红 / 小字号 / 楷体）由后端 exporter 的 CSS 提供，预览、导出、打印一致。

export function escapeHtml(s: string): string {
  return (s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/** 生成一段内联笔记 HTML（单行，不含换行，避免破坏 Markdown 段落） */
export function buildNoteHtml(content: string): string {
  const plain = (content || '').trim()
  const safe = escapeHtml(plain).replace(/\r?\n/g, '<br/>')
  return `<span class="wl-note" title="笔记">✎ ${safe}</span>`
}

// 去掉 Markdown 强调符号和空白后查找 quote，返回它在原文里的 [start, end) 位置
function compactFind(md: string, quote: string): { start: number; end: number } | null {
  const target = (quote || '').replace(/\*\*/g, '').replace(/`/g, '').replace(/\s+/g, '')
  if (!target) return null
  let compact = ''
  const map: number[] = []
  for (let i = 0; i < md.length; i++) {
    const ch = md[i]
    if (/\s/.test(ch)) continue
    if (ch === '*' && md[i + 1] === '*') {
      i += 1
      continue
    }
    if (ch === '`') continue
    compact += ch
    map.push(i)
  }
  const pos = compact.indexOf(target)
  if (pos < 0) return null
  const start = map[pos]
  const end = map[pos + target.length - 1] + 1
  return { start, end }
}

/**
 * 把笔记插到选中文字（quote）后面；找不到就附在整篇末尾。
 * 返回更新后的 Markdown。
 */
export function insertNoteIntoMarkdown(md: string, quote: string, content: string): string {
  const note = buildNoteHtml(content)
  const q = (quote || '').trim()
  const src = md || ''
  if (q) {
    let start = src.indexOf(q)
    let end = start >= 0 ? start + q.length : -1
    if (start < 0) {
      const hit = compactFind(src, q)
      if (hit) {
        start = hit.start
        end = hit.end
      }
    }
    if (start >= 0 && end > start) {
      // 如果刚好落在 **加粗** 或 `行内代码` 里，把插入点移到闭合标记后面，避免破坏 Markdown 语法
      let at = end
      if (src.startsWith('**', at)) at += 2
      if (src[at] === '`') at += 1
      return `${src.slice(0, at)} ${note}${src.slice(at)}`
    }
  }
  const trimmed = src.replace(/\s+$/, '')
  return `${trimmed}${trimmed ? '\n\n' : ''}${note}\n`
}
