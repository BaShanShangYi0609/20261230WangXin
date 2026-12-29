import { useCallback, useEffect, useState } from 'react'

// 外观与内容设置：深浅模式、强调色、主要按钮色、背景、界面字号、预览内容字号。
// 只存在当前浏览器 localStorage 里，纯前端生效，不传后端。

export type ThemeMode = 'dark' | 'light' | 'system'
export type ResolvedTheme = 'dark' | 'light'

export interface Appearance {
  /** 主题色（选中态、焦点、高亮、提示文字等），十六进制 #rrggbb */
  accent: string
  /** 主要按钮颜色；空串表示跟随主题色 */
  buttonColor: string
  /** 背景图：CSS background-image 值（'' = 不设背景；也可以是渐变或 url(...)） */
  bg: string
  /** 深色 / 浅色 / 跟随系统 */
  mode: ThemeMode
  /** 界面字号（px），默认 16；同时按比例调整固定像素的小字 */
  uiFontSize: number
  /** 相关知识点 / 原文预览字号（px），默认 16 */
  readerFontSize: number
}

export const DEFAULT_APPEARANCE: Appearance = {
  accent: '#f59e0b',
  buttonColor: '',
  bg: '',
  mode: 'dark',
  uiFontSize: 16,
  readerFontSize: 16,
}

export const ACCENT_PRESETS: { name: string; value: string }[] = [
  { name: '琥珀', value: '#f59e0b' },
  { name: '天蓝', value: '#3b82f6' },
  { name: '湖蓝', value: '#0ea5e9' },
  { name: '青绿', value: '#14b8a6' },
  { name: '翠绿', value: '#22c55e' },
  { name: '靛蓝', value: '#6366f1' },
  { name: '紫罗', value: '#a855f7' },
  { name: '玫红', value: '#f43f5e' },
  { name: '珊瑚', value: '#fb7185' },
  { name: '暖橙', value: '#f97316' },
  { name: '柠檬', value: '#eab308' },
  { name: '石墨', value: '#64748b' },
]

export const BG_PRESETS: { name: string; value: string }[] = [
  { name: '不设背景', value: '' },
  { name: '夜空蓝', value: 'radial-gradient(1200px 800px at 80% 10%, #1e3a8a 0%, #0b1120 55%, #05070d 100%)' },
  { name: '暮光紫', value: 'radial-gradient(1100px 760px at 15% 20%, #4c1d95 0%, #141026 55%, #07050d 100%)' },
  { name: '森林绿', value: 'radial-gradient(1100px 760px at 20% 15%, #14532d 0%, #0a1a12 55%, #050a07 100%)' },
  { name: '暖霞', value: 'radial-gradient(1200px 800px at 85% 15%, #7c2d12 0%, #1c120c 55%, #0a0705 100%)' },
  { name: '极光', value: 'linear-gradient(135deg, #0f172a 0%, #0e7490 38%, #1e1b4b 72%, #09090b 100%)' },
  { name: '晨雾蓝', value: 'linear-gradient(135deg, #f8fafc 0%, #dbeafe 52%, #ede9fe 100%)' },
  { name: '米纸', value: 'linear-gradient(135deg, #fffdf7 0%, #f5ead7 100%)' },
  { name: '薄荷', value: 'linear-gradient(135deg, #ecfdf5 0%, #ccfbf1 50%, #e0f2fe 100%)' },
  { name: '樱粉', value: 'radial-gradient(900px 600px at 85% 10%, #fce7f3 0%, #fff1f2 55%, #f5f3ff 100%)' },
]

function bgOf(name: string): string {
  return BG_PRESETS.find((p) => p.name === name)?.value || ''
}

export const APPEARANCE_PRESETS: { key: string; name: string; hint: string; value: Appearance }[] = [
  {
    key: 'midnight',
    name: '经典深色',
    hint: '琥珀强调色',
    value: { ...DEFAULT_APPEARANCE },
  },
  {
    key: 'clear',
    name: '清透浅色',
    hint: '蓝白 · 清爽',
    value: {
      accent: '#2563eb', buttonColor: '#2563eb', bg: bgOf('晨雾蓝'), mode: 'light', uiFontSize: 16, readerFontSize: 16,
    },
  },
  {
    key: 'paper',
    name: '护眼米白',
    hint: '暖纸 · 久看不累',
    value: {
      accent: '#b45309', buttonColor: '#b45309', bg: bgOf('米纸'), mode: 'light', uiFontSize: 16, readerFontSize: 17,
    },
  },
  {
    key: 'voyage',
    name: '夜航蓝',
    hint: '深蓝 · 低亮度',
    value: {
      accent: '#60a5fa', buttonColor: '#2563eb', bg: bgOf('夜空蓝'), mode: 'dark', uiFontSize: 16, readerFontSize: 16,
    },
  },
  {
    key: 'mint',
    name: '薄荷森系',
    hint: '浅绿 · 清新',
    value: {
      accent: '#0f766e', buttonColor: '#0f766e', bg: bgOf('薄荷'), mode: 'light', uiFontSize: 16, readerFontSize: 16,
    },
  },
]

const LS_KEY = 'wl:appearance'
const EVENT_NAME = 'wl:appearance-change'

interface Rgb {
  r: number
  g: number
  b: number
}

const WHITE: Rgb = { r: 255, g: 255, b: 255 }
const BLACK: Rgb = { r: 0, g: 0, b: 0 }

function parseHex(hex: string): Rgb | null {
  const m = /^#?([0-9a-fA-F]{6})$/.exec((hex || '').trim())
  if (!m) return null
  const n = parseInt(m[1], 16)
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 }
}

function mix(c: Rgb, target: Rgb, t: number): Rgb {
  return {
    r: Math.round(c.r + (target.r - c.r) * t),
    g: Math.round(c.g + (target.g - c.g) * t),
    b: Math.round(c.b + (target.b - c.b) * t),
  }
}

// 色阶混合比例（近似 Tailwind 的 50~950）
const SHADES: { key: string; t: number; toward: 'white' | 'black' }[] = [
  { key: '50', t: 0.95, toward: 'white' },
  { key: '100', t: 0.9, toward: 'white' },
  { key: '200', t: 0.78, toward: 'white' },
  { key: '300', t: 0.58, toward: 'white' },
  { key: '400', t: 0.3, toward: 'white' },
  { key: '500', t: 0, toward: 'white' },
  { key: '600', t: 0.12, toward: 'black' },
  { key: '700', t: 0.28, toward: 'black' },
  { key: '800', t: 0.42, toward: 'black' },
  { key: '900', t: 0.55, toward: 'black' },
  { key: '950', t: 0.7, toward: 'black' },
]

// 原来的深色中性色（与 Tailwind neutral 一致）；浅色时把明暗语义整体翻转。
const DARK_NEUTRALS: Record<string, string> = {
  50: '250 250 250', 100: '245 245 245', 200: '229 229 229', 300: '212 212 212',
  400: '163 163 163', 500: '115 115 115', 600: '82 82 82', 700: '64 64 64',
  800: '38 38 38', 900: '23 23 23', 950: '10 10 10',
}
const LIGHT_NEUTRALS: Record<string, string> = {
  50: '15 23 42', 100: '15 23 42', 200: '30 41 59', 300: '51 65 85',
  400: '71 85 105', 500: '100 116 139', 600: '148 163 184', 700: '203 213 225',
  800: '226 232 240', 900: '248 250 252', 950: '255 255 255',
}

function toLinear(v: number): number {
  const n = v / 255
  return n <= 0.04045 ? n / 12.92 : Math.pow((n + 0.055) / 1.055, 2.4)
}

function luminance(c: Rgb): number {
  return 0.2126 * toLinear(c.r) + 0.7152 * toLinear(c.g) + 0.0722 * toLinear(c.b)
}

function contrast(a: Rgb, b: Rgb): number {
  const la = luminance(a)
  const lb = luminance(b)
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05)
}

/** 按钮上文字颜色：在白字和深色字之间选对比度更高的一个。 */
function readableOn(bg: Rgb): Rgb {
  const ink: Rgb = { r: 15, g: 23, b: 42 }
  return contrast(bg, WHITE) >= contrast(bg, ink) ? WHITE : ink
}

/** 浅色界面上，把强调色向黑色压暗到至少达到指定对比度。 */
function ensureContrastOnWhite(base: Rgb, target: number): Rgb {
  for (let t = 0; t <= 1; t += 0.02) {
    const c = mix(base, BLACK, t)
    if (contrast(c, WHITE) >= target) return c
  }
  return BLACK
}

function setChannels(root: HTMLElement, name: string, color: Rgb): void {
  root.style.setProperty(name, `${color.r} ${color.g} ${color.b}`)
}

function clampNumber(value: unknown, fallback: number, min: number, max: number): number {
  const n = Number(value)
  if (!Number.isFinite(n)) return fallback
  return Math.min(max, Math.max(min, Math.round(n)))
}

export function normalizeAppearance(raw: Partial<Appearance> | null | undefined): Appearance {
  const obj = raw || {}
  const accent = typeof obj.accent === 'string' && parseHex(obj.accent) ? obj.accent.toLowerCase() : DEFAULT_APPEARANCE.accent
  const buttonColor =
    typeof obj.buttonColor === 'string' && parseHex(obj.buttonColor) ? obj.buttonColor.toLowerCase() : ''
  const mode: ThemeMode = obj.mode === 'light' || obj.mode === 'system' ? obj.mode : 'dark'
  return {
    accent,
    buttonColor,
    bg: typeof obj.bg === 'string' ? obj.bg : '',
    mode,
    uiFontSize: clampNumber(obj.uiFontSize, DEFAULT_APPEARANCE.uiFontSize, 13, 22),
    readerFontSize: clampNumber(obj.readerFontSize, DEFAULT_APPEARANCE.readerFontSize, 13, 26),
  }
}

export function resolvedTheme(mode: ThemeMode): ResolvedTheme {
  if (mode === 'light') return 'light'
  if (mode === 'dark') return 'dark'
  return typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function applyAppearance(a: Appearance, root: HTMLElement | null = document.documentElement): void {
  if (!root) return
  const theme = resolvedTheme(a.mode)
  const accent = parseHex(a.accent) ?? parseHex(DEFAULT_APPEARANCE.accent)!
  const action = parseHex(a.buttonColor) ?? accent

  root.dataset.theme = theme
  root.style.colorScheme = theme

  for (const [key, value] of Object.entries(theme === 'light' ? LIGHT_NEUTRALS : DARK_NEUTRALS)) {
    root.style.setProperty(`--wl-neutral-${key}`, value)
  }

  if (theme === 'light') {
    // 深色模式用浅色强调文字；浅色模式反过来把 50~300 压成深色，保证正文可读。
    const textTargets: [string, number][] = [['50', 9], ['100', 8], ['200', 6.5], ['300', 5.5]]
    for (const [key, target] of textTargets) {
      setChannels(root, `--wl-brand-${key}`, ensureContrastOnWhite(accent, target))
    }
    setChannels(root, '--wl-brand-400', mix(accent, BLACK, 0.08))
    setChannels(root, '--wl-brand-500', accent)
    for (const s of SHADES.filter((x) => Number(x.key) >= 600)) {
      setChannels(root, `--wl-brand-${s.key}`, mix(accent, BLACK, s.t))
    }
  } else {
    for (const s of SHADES) {
      setChannels(root, `--wl-brand-${s.key}`, mix(accent, s.toward === 'white' ? WHITE : BLACK, s.t))
    }
  }

  // 主要按钮用独立色阶，不再和选中态/提示色绑死；悬停统一压暗，保证文字对比度不下降。
  for (const s of SHADES) {
    const color = s.key === '400' ? mix(action, BLACK, 0.18) : mix(action, s.toward === 'white' ? WHITE : BLACK, s.t)
    setChannels(root, `--wl-action-${s.key}`, color)
  }
  setChannels(root, '--wl-on-action', readableOn(action))

  root.style.setProperty('--wl-bg-image', a.bg ? a.bg : 'none')
  root.style.setProperty('--wl-page-bg', theme === 'light' ? '#eef2f7' : '#0a0a0a')
  root.style.setProperty('--wl-note-text', theme === 'light' ? '#9f1239' : '#e08a8a')

  const uiScale = clampNumber(a.uiFontSize, 16, 13, 22) / 16
  const readerScale = clampNumber(a.readerFontSize, 16, 13, 26) / 16
  root.style.fontSize = `${Math.round(uiScale * 16)}px`
  root.style.setProperty('--wl-ui-scale', String(uiScale))
  root.style.setProperty('--wl-reader-scale', String(readerScale))
}

/** 把本地预览 iframe 按阅读字号整体缩放（等比放大，保留原有排版结构）。 */
export function applyReaderZoom(doc: Document | null | undefined, readerFontSize: number): void {
  if (!doc?.documentElement) return
  const size = clampNumber(readerFontSize, DEFAULT_APPEARANCE.readerFontSize, 13, 26)
  doc.documentElement.style.setProperty('zoom', String(size / 16))
}

export function loadAppearance(): Appearance {
  try {
    const raw = localStorage.getItem(LS_KEY)
    if (!raw) return { ...DEFAULT_APPEARANCE }
    return normalizeAppearance(JSON.parse(raw) as Partial<Appearance>)
  } catch {
    return { ...DEFAULT_APPEARANCE }
  }
}

export function saveAppearance(next: Appearance): void {
  const a = normalizeAppearance(next)
  try {
    localStorage.setItem(LS_KEY, JSON.stringify(a))
  } catch {
    // localStorage 满了（比如背景图太大）就只应用不持久化
  }
  applyAppearance(a)
  window.dispatchEvent(new CustomEvent<Appearance>(EVENT_NAME, { detail: a }))
}

export function useAppearance(): [Appearance, (next: Appearance) => void] {
  const [appearance, setAppearance] = useState<Appearance>(() => loadAppearance())

  useEffect(() => {
    const onCustom = (e: Event) => {
      const detail = (e as CustomEvent<Appearance>).detail
      if (detail) setAppearance(normalizeAppearance(detail))
    }
    const onStorage = (e: StorageEvent) => {
      if (e.key === LS_KEY) setAppearance(loadAppearance())
    }
    window.addEventListener(EVENT_NAME, onCustom)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(EVENT_NAME, onCustom)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const update = useCallback((next: Appearance) => {
    saveAppearance(next)
  }, [])

  return [appearance, update]
}

/** 启动时同步一次，并在“跟随系统”时监听系统深浅色切换。 */
let appearanceSyncStarted = false
export function startAppearanceSync(): void {
  applyAppearance(loadAppearance())
  if (appearanceSyncStarted) return
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
  appearanceSyncStarted = true
  const media = window.matchMedia('(prefers-color-scheme: dark)')
  const onSystemChange = () => {
    const current = loadAppearance()
    if (current.mode === 'system') applyAppearance(current)
  }
  if (typeof media.addEventListener === 'function') media.addEventListener('change', onSystemChange)
  else media.addListener(onSystemChange)
}

/** 把本地图片压到最大 1600px 宽的 JPEG dataURL，避免 localStorage 撑爆 */
export function imageFileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!file.type.startsWith('image/')) {
      reject(new Error('请选择图片文件'))
      return
    }
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('读取图片失败'))
    reader.onload = () => {
      const src = String(reader.result || '')
      const img = new Image()
      img.onerror = () => reject(new Error('这张图片无法解析，换一张试试'))
      img.onload = () => {
        const maxW = 1600
        const scale = img.width > maxW ? maxW / img.width : 1
        const w = Math.max(1, Math.round(img.width * scale))
        const h = Math.max(1, Math.round(img.height * scale))
        const canvas = document.createElement('canvas')
        canvas.width = w
        canvas.height = h
        const ctx = canvas.getContext('2d')
        if (!ctx) {
          resolve(src)
          return
        }
        ctx.drawImage(img, 0, 0, w, h)
        try {
          resolve(canvas.toDataURL('image/jpeg', 0.78))
        } catch {
          resolve(src)
        }
      }
      img.src = src
    }
    reader.readAsDataURL(file)
  })
}
