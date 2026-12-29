import type { NoteOut } from '../api/types'

/**
 * 把相关知识点模块笔记就地注入到预览 iframe 的 DOM 中。
 *
 * - 每条笔记归属于一个标题部分，显示为可折叠的 details；
 * - 有原文片段时放在该部分内命中段落之后，没有时放在该部分末尾；
 * - 同一部分的多个笔记保持创建顺序，分布在各段旁，而不是全堆在文末。
 */
export function applyTextbookNotes(
  doc: Document,
  notes: NoteOut[],
  onDelete: (id: number) => void,
  onAddNote?: (partKey: string, title: string) => void,
): void {
  const article = doc.querySelector('.tb')
  if (!article) return
  doc.querySelectorAll('details.wl-module-note').forEach((el) => el.remove())
  doc.querySelectorAll('.wl-part-mark').forEach((el) => el.remove())

  let style = doc.getElementById('wl-module-note-style')
  if (!style) {
    style = doc.createElement('style')
    style.id = 'wl-module-note-style'
    style.textContent = [
      'details.wl-module-note{display:block;margin:10px 0 14px;padding:7px 11px;border:1px solid #f3c8c8;border-left:3px solid #d67b7b;border-radius:7px;background:#fff5f5;color:#a84141;font:400 13px/1.7 "KaiTi","STKaiti","KaiTi SC","FangSong",serif;break-inside:avoid}',
      'details.wl-module-note>summary{cursor:pointer;list-style:none;font-weight:600;color:#a84141;user-select:none}',
      'details.wl-module-note>summary::-webkit-details-marker{display:none}',
      'details.wl-module-note>summary::before{content:"▸";display:inline-block;margin-right:5px;transition:transform .15s}',
      'details.wl-module-note[open]>summary::before{transform:rotate(90deg)}',
      'details.wl-module-note .wl-note-body{display:block;white-space:pre-wrap;word-break:break-word;margin-top:6px;padding-top:6px;border-top:1px dashed #efb1b1}',
      'details.wl-module-note .wl-note-foot{margin-top:5px;text-align:right;font:11px/1.4 -apple-system,"Microsoft YaHei",sans-serif;color:#b88383}',
      'details.wl-module-note .wl-note-del{cursor:pointer;border:0;border-radius:4px;background:transparent;color:#b45309;padding:1px 4px}',
      'details.wl-module-note .wl-note-del:hover{background:#fee2e2;color:#b91c1c}',
      '.wl-part-mark{display:inline-flex;vertical-align:middle;align-items:center;gap:2px;margin-left:8px;padding:2px 6px;border:1px solid #5eead4;border-radius:5px;background:#f0fdfa;color:#0f766e!important;font:600 11px/1.25 -apple-system,"Microsoft YaHei","PingFang SC",sans-serif!important;letter-spacing:0!important;text-align:left;text-indent:0;white-space:nowrap;cursor:pointer}',
      '.wl-part-mark:hover{background:#ccfbf1;border-color:#0f766e}',
    ].join('\n')
    doc.head.appendChild(style)
  }

  const headings = Array.from(article.querySelectorAll('h1,h2,h3,h4,h5,h6'))
  // 每个标题部分旁都放一个「记」按钮（已有笔记时显示数量），点击直接为该部分加笔记。
  if (onAddNote) {
    headings.forEach((heading, index) => {
      const title = (heading.textContent || '').trim().slice(0, 120)
      const count = notes.filter((n) => n.section_key === `heading:${index}`).length
      const mark = doc.createElement('button')
      mark.type = 'button'
      mark.className = 'wl-part-mark'
      mark.textContent = count > 0 ? `记 ${count}` : '记'
      mark.title = `给「${title}」这一部分加笔记`
      mark.addEventListener('click', (event) => {
        event.preventDefault()
        event.stopPropagation()
        onAddNote(`heading:${index}`, title)
      })
      heading.appendChild(mark)
    })
  }
  const byPart = new Map<number, NoteOut[]>()
  for (const note of notes) {
    const m = /^heading:(\d+)$/.exec(note.section_key || '')
    const index = m ? Number(m[1]) : (note.section_key === 'whole' ? -1 : -2)
    if (index < -1 || index >= headings.length) continue
    const list = byPart.get(index) || []
    list.push(note)
    byPart.set(index, list)
  }

  const lastAfterAnchor = new Map<Element, Element>()
  for (const [index, items] of byPart) {
    const heading = index >= 0 ? headings[index] : null
    const level = heading ? Number(heading.tagName.slice(1)) : 0
    const boundary = heading ? headings.slice(index + 1).find((h) => Number(h.tagName.slice(1)) <= level) || null : null
    const scope: Element[] = []
    if (heading) {
      for (let node = heading.nextElementSibling; node && node !== boundary; node = node.nextElementSibling) {
        if (!(node as HTMLElement).classList?.contains('wl-module-note')) scope.push(node)
      }
    } else {
      scope.push(...Array.from(article.children))
    }
    for (const note of items) {
      const details = doc.createElement('details')
      details.className = 'wl-note wl-module-note'
      details.dataset.noteId = String(note.id)
      details.dataset.notePart = note.section_key
      const summary = doc.createElement('summary')
      summary.textContent = `✎ 笔记 · ${note.section_title || '本部分'}`
      const body = doc.createElement('span')
      body.className = 'wl-note-body'
      body.textContent = note.content
      const foot = doc.createElement('div')
      foot.className = 'wl-note-foot'
      const del = doc.createElement('button')
      del.type = 'button'
      del.className = 'wl-note-del'
      del.textContent = '删除这条笔记'
      del.title = '删除这条笔记'
      del.addEventListener('click', (event) => {
        event.preventDefault()
        event.stopPropagation()
        if (doc.defaultView?.confirm('删除这条笔记？')) onDelete(note.id)
      })
      foot.appendChild(del)
      details.append(summary, body, foot)

      const quote = (note.quote || '').replace(/\s+/g, '')
      const hit = quote
        ? scope.find((el) => !el.querySelector('.wl-module-note') && (el.textContent || '').replace(/\s+/g, '').includes(quote))
        : undefined
      if (hit) {
        const previous = lastAfterAnchor.get(hit)
        if (previous?.parentElement) previous.after(details)
        else hit.after(details)
        lastAfterAnchor.set(hit, details)
      } else {
        // 没有命中原文片段（或手动笔记没选区）时，落在该部分的最末，仍在所属标题范围内。
        if (boundary) boundary.before(details)
        else article.append(details)
      }
    }
  }
}
