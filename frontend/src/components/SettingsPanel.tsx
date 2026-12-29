import { useRef, useState } from 'react'
import type { ChangeEvent, ReactNode } from 'react'
import {
  ACCENT_PRESETS,
  APPEARANCE_PRESETS,
  BG_PRESETS,
  DEFAULT_APPEARANCE,
  imageFileToDataUrl,
  useAppearance,
} from '../lib/appearance'
import type { Appearance, ThemeMode } from '../lib/appearance'
import { cls } from '../lib/cls'
import { useToast } from './Toast'

interface Props {
  /** 从右上角「设置」打开的抽屉，传入关闭回调 */
  onClose?: () => void
}

const MODES: { value: ThemeMode; label: string; symbol: string }[] = [
  { value: 'dark', label: '深色', symbol: '☾' },
  { value: 'light', label: '浅色', symbol: '☀' },
  { value: 'system', label: '跟随系统', symbol: '◐' },
]

// 设置抽屉：外观配色、字体阅读两大分类，从资料库右上角「设置」打开。
export default function SettingsPanel({ onClose }: Props) {
  const toast = useToast()
  const [appearance, setAppearance] = useAppearance()
  const [urlInput, setUrlInput] = useState('')
  const [busy, setBusy] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  // 滑块会连续触发 input；用 ref 串起同一帧里的多次修改，避免后一次拿旧 state 盖掉前一次。
  const latestRef = useRef(appearance)
  latestRef.current = appearance
  const effectiveAction = appearance.buttonColor || appearance.accent

  function patch(next: Partial<Appearance>) {
    const merged = { ...latestRef.current, ...next }
    latestRef.current = merged
    setAppearance(merged)
  }

  function setAccent(accent: string) {
    const value = accent.toLowerCase()
    const current = latestRef.current
    const actionFollows = !current.buttonColor || current.buttonColor.toLowerCase() === current.accent.toLowerCase()
    patch({ accent: value, buttonColor: actionFollows ? '' : current.buttonColor })
  }

  function applyPreset(value: Appearance) {
    // 一键配色只换颜色与明暗，保留用户已经选好的字号。
    const current = latestRef.current
    latestRef.current = { ...value, uiFontSize: current.uiFontSize, readerFontSize: current.readerFontSize }
    setAppearance(latestRef.current)
    setUrlInput('')
  }

  async function onPickImage(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (fileRef.current) fileRef.current.value = ''
    if (!file) return
    setBusy(true)
    try {
      const dataUrl = await imageFileToDataUrl(file)
      if (dataUrl.length > 4_000_000) {
        toast.push('图片压缩后仍然太大，换一张小一点的图试试', 'err')
        return
      }
      patch({ bg: `url("${dataUrl}")` })
      setUrlInput('')
      toast.push('背景图片已应用（保存在当前浏览器）', 'ok')
    } catch (err) {
      toast.push(err instanceof Error ? err.message : '读取图片失败', 'err')
    } finally {
      setBusy(false)
    }
  }

  function applyUrl() {
    const u = urlInput.trim()
    if (!/^https?:\/\//i.test(u)) {
      toast.push('先填一个以 http:// 或 https:// 开头的图片链接', 'err')
      return
    }
    patch({ bg: `url("${u.replace(/"/g, '%22')}")` })
    toast.push('已应用网络背景图', 'ok')
  }

  return (
    <section className="rounded-2xl border border-neutral-800 bg-neutral-900 p-4 text-neutral-100 shadow-xl shadow-black/10">
      <div className="mb-3 flex items-start justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-neutral-100">
            <span aria-hidden="true">⚙</span> 设置
          </h2>
          <p className="mt-0.5 text-[11px] leading-relaxed text-neutral-500">设置只保存在当前浏览器，改动立即生效</p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={() => {
              latestRef.current = { ...DEFAULT_APPEARANCE }
              setAppearance(latestRef.current)
              setUrlInput('')
              toast.push('已恢复默认设置', 'ok')
            }}
            className="rounded-md px-1.5 py-1 text-[11px] text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
          >
            恢复默认
          </button>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭设置"
              className="rounded-md px-2 py-1 text-sm text-neutral-500 hover:bg-neutral-800 hover:text-neutral-100"
            >
              ×
            </button>
          )}
        </div>
      </div>

      <SettingsGroup title="外观与配色">
      {/* 一键配色 */}
      <SettingsSection title="一键配色" hint="整页明暗与色调一起换">
        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3 xl:grid-cols-2">
          {APPEARANCE_PRESETS.map((preset) => {
            const value = preset.value
            const active =
              appearance.mode === value.mode &&
              appearance.accent === value.accent &&
              effectiveAction === (value.buttonColor || value.accent) &&
              appearance.bg === value.bg
            return (
              <button
                key={preset.key}
                type="button"
                onClick={() => applyPreset(value)}
                className={cls(
                  'flex min-w-0 items-center gap-2 rounded-lg border px-2 py-1.5 text-left transition-colors',
                  active
                    ? 'border-brand-400 bg-brand-500/15 text-brand-200'
                    : 'border-neutral-800 bg-neutral-950/40 text-neutral-300 hover:border-neutral-600 hover:text-neutral-100',
                )}
              >
                <span
                  aria-hidden="true"
                  className="h-6 w-6 shrink-0 rounded-full border border-black/15 shadow-sm"
                  style={{ background: `linear-gradient(135deg, ${value.buttonColor || value.accent} 0 50%, ${value.bg || (value.mode === 'light' ? '#eef2f7' : '#171717')} 50% 100%)` }}
                />
                <span className="min-w-0">
                  <span className="block truncate text-[11px] font-medium">{preset.name}</span>
                  <span className="block truncate text-[10px] text-neutral-500">{preset.hint}</span>
                </span>
              </button>
            )
          })}
        </div>
      </SettingsSection>

      {/* 明暗模式 */}
      <SettingsSection title="界面模式" hint="浅色主题会把菜单、面板、输入框一起切为亮色">
        <div className="grid grid-cols-3 gap-1 rounded-lg bg-neutral-950/50 p-1">
          {MODES.map((m) => (
            <button
              key={m.value}
              type="button"
              aria-pressed={appearance.mode === m.value}
              onClick={() => patch({ mode: m.value })}
              className={cls(
                'flex items-center justify-center gap-1 rounded-md px-1 py-1.5 text-[11px] font-medium transition-colors',
                appearance.mode === m.value
                  ? 'bg-brand-500/20 text-brand-200 ring-1 ring-brand-400/40'
                  : 'text-neutral-400 hover:bg-neutral-800 hover:text-neutral-100',
              )}
            >
              <span aria-hidden="true" className="text-[13px] leading-none">{m.symbol}</span>
              {m.label}
            </button>
          ))}
        </div>
      </SettingsSection>

      {/* 颜色 */}
      <SettingsSection title="主题颜色" hint="选中态、焦点边框、链接与高亮">
        <ColorSwatches value={appearance.accent} onChange={setAccent} />
        <div className="mt-1.5 flex items-center gap-2">
          <input
            type="color"
            aria-label="自定义主题颜色"
            value={appearance.accent}
            onChange={(e) => setAccent(e.target.value)}
            className="h-7 w-9 shrink-0 cursor-pointer rounded-md border border-neutral-700 bg-neutral-900 p-0.5"
          />
          <span className="text-[11px] text-neutral-500">自定义主题色</span>
          <code className="ml-auto rounded bg-neutral-950/60 px-1.5 py-0.5 text-[10px] uppercase text-neutral-400">
            {appearance.accent}
          </code>
        </div>
      </SettingsSection>

      <SettingsSection title="主要按钮颜色" hint="生成、保存、发送、插入等主要操作按钮">
        <ColorSwatches value={effectiveAction} onChange={(c) => patch({ buttonColor: c.toLowerCase() })} />
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          <input
            type="color"
            aria-label="自定义主要按钮颜色"
            value={effectiveAction}
            onChange={(e) => patch({ buttonColor: e.target.value.toLowerCase() })}
            className="h-7 w-9 shrink-0 cursor-pointer rounded-md border border-neutral-700 bg-neutral-900 p-0.5"
          />
          <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-neutral-400">
            <input
              type="checkbox"
              checked={!appearance.buttonColor}
              onChange={(e) => patch({ buttonColor: e.target.checked ? '' : effectiveAction })}
              className="h-3.5 w-3.5 accent-brand-500"
            />
            跟随主题色
          </label>
          <span
            className="ml-auto rounded-md bg-action-500 px-2 py-1 text-[10px] font-semibold text-on-action shadow-sm"
            aria-hidden="true"
          >
            按钮预览
          </span>
        </div>
      </SettingsSection>

      {/* 背景 */}
      <SettingsSection title="背景" hint="页面底图；浅色主题推荐浅色氛围">
        <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-5 xl:grid-cols-4">
          {BG_PRESETS.map((p) => {
            const active = appearance.bg === p.value
            return (
              <button
                key={p.name}
                type="button"
                aria-pressed={active}
                title={p.name}
                onClick={() => patch({ bg: p.value })}
                className={cls(
                  'relative h-12 overflow-hidden rounded-lg border text-[10px] transition-colors',
                  active
                    ? 'border-brand-400 ring-2 ring-brand-400/40'
                    : 'border-neutral-700 hover:border-neutral-500',
                )}
                style={p.value ? { backgroundImage: p.value, backgroundSize: 'cover' } : { backgroundColor: 'rgb(var(--wl-neutral-800))' }}
              >
                <span
                  className={cls(
                    'absolute inset-x-0 bottom-0 truncate px-1 py-0.5 text-center',
                    p.value ? 'bg-black/55 text-white' : 'text-neutral-300',
                  )}
                >
                  {p.name}
                </span>
              </button>
            )
          })}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={(e) => void onPickImage(e)} />
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            disabled={busy}
            className="h-8 rounded-md bg-neutral-800 px-2.5 text-[11px] font-medium text-neutral-200 transition-colors hover:bg-neutral-700 disabled:opacity-50"
          >
            {busy ? '处理图片中…' : '上传本地图片'}
          </button>
          <input
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="或粘贴图片链接 https://…"
            className="h-8 min-w-[130px] flex-1 rounded-md border border-neutral-700 bg-neutral-950 px-2.5 text-[11px] text-neutral-100 outline-none placeholder:text-neutral-600 focus:border-brand-400/60"
          />
          <button
            type="button"
            onClick={applyUrl}
            className="h-8 rounded-md bg-neutral-800 px-2.5 text-[11px] text-neutral-200 transition-colors hover:bg-neutral-700"
          >
            用链接
          </button>
        </div>
      </SettingsSection>
      </SettingsGroup>

      <SettingsGroup title="字体与阅读">
      {/* 字体 */}
      <SettingsSection title="字体大小" hint="界面字号影响菜单与面板；预览字号等比缩放相关知识点和原文">
        <RangeRow
          label="界面字号"
          value={appearance.uiFontSize}
          min={13}
          max={22}
          onChange={(value) => patch({ uiFontSize: value })}
        />
        <RangeRow
          label="预览内容字号"
          value={appearance.readerFontSize}
          min={13}
          max={26}
          onChange={(value) => patch({ readerFontSize: value })}
        />
        <div className="mt-1 rounded-lg border border-neutral-800 bg-neutral-950/40 px-2.5 py-2 text-neutral-300" style={{ fontSize: appearance.readerFontSize }}>
          春眠不觉晓，处处闻啼鸟。<span className="text-neutral-500">（预览效果）</span>
        </div>
      </SettingsSection>
      </SettingsGroup>
    </section>
  )
}

function SettingsGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mt-4 rounded-xl border border-neutral-800 bg-neutral-950/30 px-3 pb-1 pt-2.5">
      <h3 className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-brand-200">
        <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full bg-brand-400" />
        {title}
      </h3>
      {children}
    </div>
  )
}

function SettingsSection({ title, hint, children }: { title: string; hint: string; children: ReactNode }) {
  return (
    <div className="mt-3 border-t border-neutral-800 pt-2.5">
      <div className="mb-1.5 flex items-baseline justify-between gap-2">
        <h4 className="shrink-0 whitespace-nowrap text-xs font-medium text-neutral-200">{title}</h4>
        <span className="min-w-0 flex-1 truncate text-right text-[10px] text-neutral-500">{hint}</span>
      </div>
      {children}
    </div>
  )
}

function ColorSwatches({ value, onChange }: { value: string; onChange: (color: string) => void }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {ACCENT_PRESETS.map((p) => {
        const active = value.toLowerCase() === p.value.toLowerCase()
        return (
          <button
            key={p.value}
            type="button"
            title={p.name}
            aria-label={`颜色：${p.name}`}
            aria-pressed={active}
            onClick={() => onChange(p.value)}
            className={cls(
              'h-5 w-5 rounded-full border-2 transition-transform hover:scale-110',
              active ? 'border-neutral-100 ring-2 ring-brand-400/70' : 'border-transparent ring-1 ring-neutral-700',
            )}
            style={{ backgroundColor: p.value }}
          />
        )
      })}
    </div>
  )
}

function RangeRow({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string
  value: number
  min: number
  max: number
  onChange: (value: number) => void
}) {
  return (
    <label className="mb-2 block">
      <span className="mb-1 flex items-center justify-between text-[11px] text-neutral-400">
        {label}
        <span className="tabular-nums text-neutral-500">{value}px</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={1}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="h-1.5 w-full cursor-pointer accent-brand-500"
      />
    </label>
  )
}
