// 锚点定位：在预览 iframe 的 document 里找到目标元素，滚动过去并加高亮。
// 高亮 class（.wl-highlight / .wl-faded / .bbox-hl）已在后端生成的预览 CSS 里定义好，这里只加 class / 插元素。
import type { AnchorValue } from '../api/types'

export interface AnchorTarget {
  anchorType: string
  anchorValue: AnchorValue
}

const FADE_MS = 2600

export function clearHighlights(doc: Document): void {
  doc.querySelectorAll('.wl-highlight').forEach((el) => el.classList.remove('wl-highlight', 'wl-faded'))
  doc.querySelectorAll('.bbox-hl').forEach((el) => el.remove())
}

function flash(el: Element): void {
  el.classList.add('wl-highlight')
  window.setTimeout(() => el.classList.add('wl-faded'), FADE_MS)
}

/** 按锚点里的 quote 前 10 个非空白字符兜底找块（索引对不上时用） */
function findByQuote(doc: Document, quote?: string): Element | null {
  if (!quote) return null
  const key = quote.replace(/\s+/g, '').slice(0, 10)
  if (!key) return null
  const cands = Array.from(doc.querySelectorAll('[data-block-idx], .slide, .img-wrap'))
  for (const el of cands) {
    const text = (el.textContent || '').replace(/\s+/g, '')
    if (text.includes(key)) return el
  }
  return null
}

/** 在定位父元素（.pdf-page 或 .img-wrap）里按 0~1 比例框插一个高亮框 */
function makeBboxOverlay(parent: Element, bbox: number[]): HTMLElement {
  const doc = parent.ownerDocument
  const box = doc.createElement('div')
  box.className = 'bbox-hl'
  const [x0, y0, x1, y1] = bbox
  box.style.left = `${x0 * 100}%`
  box.style.top = `${y0 * 100}%`
  box.style.width = `${Math.max(x1 - x0, 0) * 100}%`
  box.style.height = `${Math.max(y1 - y0, 0) * 100}%`
  parent.appendChild(box)
  window.setTimeout(() => box.classList.add('wl-faded'), FADE_MS)
  return box
}

// 滚动到元素：直接用 iframe 自己的 window.scrollTo 算坐标（比 scrollIntoView 稳，
// 尤其在 iframe 刚从隐藏切回显示、或元素本身比屏幕还高的时候）
function scrollCenter(el: Element): void {
  const doc = el.ownerDocument
  const win = doc.defaultView
  if (!win) {
    el.scrollIntoView({ block: 'center' })
    return
  }
  const rect = el.getBoundingClientRect()
  const viewH = win.innerHeight || doc.documentElement.clientHeight || 600
  const viewW = win.innerWidth || doc.documentElement.clientWidth || 800
  // 元素很高（比如整页幻灯）就顶部对齐并留点余量，否则竖直居中
  const top =
    rect.height > viewH * 0.9
      ? rect.top + win.scrollY - 12
      : rect.top + win.scrollY - Math.max(0, (viewH - rect.height) / 2)
  // 比屏幕宽的元素（如 PDF 页）左对齐，否则保持当前横向位置
  const left = rect.width > viewW ? rect.left + win.scrollX - 8 : win.scrollX
  try {
    win.scrollTo({ top: Math.max(0, top), left: Math.max(0, left), behavior: 'smooth' })
  } catch {
    win.scrollTo(Math.max(0, left), Math.max(0, top))
  }
}

export interface LocateResult {
  ok: boolean
  reason?: string
}

export function locateAnchor(doc: Document, target: AnchorTarget): LocateResult {
  clearHighlights(doc)
  const { anchorType, anchorValue: av } = target

  if (anchorType === 'docx_para') {
    let el: Element | null = null
    if (typeof av.block_idx === 'number') el = doc.querySelector(`[data-block-idx="${av.block_idx}"]`)
    if (!el && typeof av.para_index === 'number') el = doc.querySelector(`[data-para-index="${av.para_index}"]`)
    if (!el) el = findByQuote(doc, av.quote)
    if (!el) return { ok: false, reason: '没在预览里找到对应段落' }
    scrollCenter(el)
    flash(el)
    return { ok: true }
  }

  if (anchorType === 'pptx_shape') {
    const slide = typeof av.slide_index === 'number' ? doc.getElementById(`slide-${av.slide_index}`) : null
    if (!slide) return { ok: false, reason: '没在预览里找到对应幻灯片' }
    let el: Element | null = null
    if (typeof av.shape_index === 'number') el = slide.querySelector(`[data-shape-index="${av.shape_index}"]`)
    const t = el || slide
    scrollCenter(t)
    flash(t)
    return { ok: true }
  }

  if (anchorType === 'pdf_bbox') {
    const page = typeof av.page === 'number' ? doc.querySelector(`.pdf-page[data-page="${av.page}"]`) : null
    if (!page) return { ok: false, reason: '没在预览里找到对应 PDF 页' }
    // 同一段的每一行都加高亮；再按 bbox 画一个框
    if (typeof av.block_idx === 'number') {
      page.querySelectorAll(`[data-block-idx="${av.block_idx}"]`).forEach((line) => flash(line))
    }
    let target: Element = page
    if (Array.isArray(av.bbox) && av.bbox.length === 4) target = makeBboxOverlay(page, av.bbox)
    scrollCenter(target)
    return { ok: true }
  }

  if (anchorType === 'image_bbox') {
    const wrap = typeof av.asset_id === 'number' ? doc.querySelector(`.img-wrap[data-asset-id="${av.asset_id}"]`) : null
    if (!wrap) return { ok: false, reason: '没在预览里找到对应图片' }
    if (Array.isArray(av.bbox) && av.bbox.length === 4) {
      scrollCenter(makeBboxOverlay(wrap, av.bbox))
    } else {
      scrollCenter(wrap)
    }
    return { ok: true }
  }

  if (anchorType === 'code_block') {
    const fi = av.file_idx
    const sl = av.start_line
    let el: Element | null = null
    if (typeof fi === 'number' && typeof sl === 'number') {
      el = doc.querySelector(`.code-chunk[data-file-idx="${fi}"][data-start-line="${sl}"]`)
    }
    if (!el && typeof fi === 'number') el = doc.querySelector(`.code-file[data-file-idx="${fi}"]`)
    if (!el) return { ok: false, reason: '没在预览里找到对应代码位置' }
    scrollCenter(el)
    flash(el)
    return { ok: true }
  }

  return { ok: false, reason: '这个节点没有可定位的原文（手工节点）' }
}
