import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { ProviderOut } from '../api/types'
import { cls } from '../lib/cls'
import { useToast } from './Toast'

// 常见提供商的预设（都是 OpenAI 兼容的 /chat/completions 接口），用户也可以选「自定义」自己填
const PRESETS: { key: string; label: string; name: string; base_url: string; model: string }[] = [
  { key: 'deepseek', label: 'DeepSeek', name: 'DeepSeek', base_url: 'https://api.deepseek.com', model: 'deepseek-v4-pro' },
  { key: 'openai', label: 'OpenAI', name: 'OpenAI', base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
  { key: 'qwen', label: '通义千问（兼容模式）', name: '通义千问', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
  { key: 'kimi', label: 'Kimi（月之暗面）', name: 'Kimi', base_url: 'https://api.moonshot.cn/v1', model: 'moonshot-v1-8k' },
  { key: 'zhipu', label: '智谱 GLM', name: '智谱 GLM', base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4-flash' },
  { key: 'siliconflow', label: '硅基流动', name: '硅基流动', base_url: 'https://api.siliconflow.cn/v1', model: 'deepseek-ai/DeepSeek-V3' },
  { key: 'ollama', label: 'Ollama 本地（无需 Key）', name: 'Ollama 本地', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:7b' },
  { key: 'custom', label: '自定义（OpenAI 兼容）', name: '', base_url: '', model: '' },
]

interface FormState {
  id: number | null
  preset: string
  name: string
  base_url: string
  model: string
  api_key: string
  is_default: boolean
}

const EMPTY_FORM: FormState = {
  id: null,
  preset: 'deepseek',
  name: 'DeepSeek',
  base_url: 'https://api.deepseek.com',
  model: 'deepseek-v4-pro',
  api_key: '',
  is_default: false,
}

interface TestState {
  ok: boolean
  message: string
  latency_ms?: number | null
}

export default function AiSettingsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['ai-providers'], queryFn: api.listProviders, enabled: open })

  const [form, setForm] = useState<FormState>(EMPTY_FORM)
  const [busy, setBusy] = useState(false)
  const [testingId, setTestingId] = useState<number | null>(null)
  const [testResults, setTestResults] = useState<Record<number, TestState>>({})

  // 每次打开都重置表单和测试结果
  useEffect(() => {
    if (open) {
      setForm(EMPTY_FORM)
      setTestResults({})
      setBusy(false)
      setTestingId(null)
    }
  }, [open])

  if (!open) return null

  const items: ProviderOut[] = q.data?.items ?? []
  const editing = form.id !== null

  async function refresh() {
    await qc.invalidateQueries({ queryKey: ['ai-providers'] })
  }

  function onPresetChange(key: string) {
    const p = PRESETS.find((x) => x.key === key)
    if (!p) return
    setForm((f) => ({ ...f, preset: key, name: p.name, base_url: p.base_url, model: p.model }))
  }

  function startEdit(p: ProviderOut) {
    setForm({
      id: p.id,
      preset: 'custom',
      name: p.name,
      base_url: p.base_url,
      model: p.model,
      api_key: '',
      is_default: p.is_default,
    })
    setTestResults({})
  }

  async function submit() {
    if (busy) return
    const name = form.name.trim()
    const base_url = form.base_url.trim()
    const model = form.model.trim()
    if (!name || !base_url || !model) {
      toast.push('名称、Base URL、模型名都要填', 'err')
      return
    }
    setBusy(true)
    try {
      if (editing && form.id !== null) {
        await api.updateProvider(form.id, {
          name,
          base_url,
          model,
          api_key: form.api_key.trim() ? form.api_key.trim() : undefined,
          is_default: form.is_default,
        })
        toast.push('已保存修改', 'ok')
      } else {
        await api.createProvider({
          name,
          base_url,
          model,
          api_key: form.api_key.trim(),
          is_default: form.is_default,
        })
        toast.push('已添加 AI 提供商', 'ok')
      }
      setForm(EMPTY_FORM)
      await refresh()
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '保存失败', 'err')
    } finally {
      setBusy(false)
    }
  }

  async function setDefault(p: ProviderOut) {
    try {
      await api.updateProvider(p.id, { is_default: true })
      await refresh()
      toast.push(`默认 AI 已切换为「${p.name}」`, 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '设置失败', 'err')
    }
  }

  async function runTest(p: ProviderOut) {
    if (testingId !== null) return
    setTestingId(p.id)
    try {
      const res = await api.testProvider(p.id)
      setTestResults((prev) => ({ ...prev, [p.id]: { ok: res.ok, message: res.message, latency_ms: res.latency_ms } }))
    } catch (e) {
      setTestResults((prev) => ({ ...prev, [p.id]: { ok: false, message: e instanceof Error ? e.message : '测试失败' } }))
    } finally {
      setTestingId(null)
    }
  }

  async function remove(p: ProviderOut) {
    if (!window.confirm(`删除 AI 提供商「${p.name}」？它的 API Key 也会从本机删除。`)) return
    try {
      await api.deleteProvider(p.id)
      if (form.id === p.id) setForm(EMPTY_FORM)
      await refresh()
      toast.push('已删除', 'ok')
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '删除失败', 'err')
    }
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center overflow-y-auto bg-black/60 p-3 md:items-center">
      <div className="my-auto w-full max-w-2xl rounded-2xl border border-neutral-700 bg-neutral-900 p-4 text-neutral-100 shadow-2xl md:p-5">
        {/* 头部 */}
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <h2 className="text-base font-semibold">AI 配置</h2>
            <p className="mt-1 text-xs leading-relaxed text-neutral-500">
              自己接入 AI：可以加多个提供商，各填各的 Key，选一个「默认」用于相关知识点生成和 AI 对话；生成面板和对话框里也能单独切换。
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="shrink-0 rounded-md px-2 py-1 text-sm text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-100"
          >
            关闭
          </button>
        </div>

        {/* 已添加的提供商 */}
        <div className="mt-4 space-y-2">
          {q.isLoading && <div className="text-xs text-neutral-500">加载中…</div>}
          {q.error && <div className="text-xs text-rose-300">{q.error instanceof Error ? q.error.message : '加载失败'}</div>}
          {!q.isLoading && items.length === 0 && (
            <div className="rounded-lg border border-neutral-800 bg-neutral-950/60 px-3 py-3 text-xs leading-relaxed text-neutral-400">
              还没有配置任何 AI。
              {q.data?.env_fallback && (
                <>
                  {' '}
                  目前暂用 backend/.env 里的 DeepSeek（DEEPSEEK_API_KEY），也可以在下面加一个更方便在页面里管理。
                </>
              )}
            </div>
          )}

          {items.map((p) => {
            const t = testResults[p.id]
            return (
              <div key={p.id} className="rounded-lg border border-neutral-800 bg-neutral-950/50 px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-neutral-100">{p.name}</span>
                  {p.is_default && (
                    <span className="rounded bg-brand-500/15 px-1.5 py-0.5 text-[11px] font-medium text-brand-300 ring-1 ring-brand-400/30">
                      默认
                    </span>
                  )}
                  <span className="rounded bg-neutral-800 px-1.5 py-0.5 text-[11px] text-neutral-300">{p.model}</span>
                  <span className="text-[11px] text-neutral-500">
                    {p.has_key ? `Key：${p.api_key_hint}` : '未填 Key'}
                  </span>
                  <span className="ml-auto flex flex-wrap items-center gap-1">
                    {!p.is_default && (
                      <SmallBtn onClick={() => void setDefault(p)}>设为默认</SmallBtn>
                    )}
                    <SmallBtn onClick={() => void runTest(p)} disabled={testingId !== null}>
                      {testingId === p.id ? '测试中…' : '测试连接'}
                    </SmallBtn>
                    <SmallBtn onClick={() => startEdit(p)}>编辑</SmallBtn>
                    <SmallBtn tone="danger" onClick={() => void remove(p)}>
                      删除
                    </SmallBtn>
                  </span>
                </div>
                <div className="mt-1.5 break-all text-[11px] text-neutral-500">{p.base_url}</div>
                {t && (
                  <div className={cls('mt-1.5 text-[11px] leading-relaxed', t.ok ? 'text-emerald-300' : 'text-rose-300')}>
                    {t.ok ? '连接成功：' : '连接失败：'}
                    {t.message}
                    {t.latency_ms != null && `（${(t.latency_ms / 1000).toFixed(1)} 秒）`}
                  </div>
                )}
              </div>
            )
          })}
        </div>

        {/* 添加 / 编辑表单 */}
        <div className="mt-4 rounded-xl border border-neutral-800 bg-neutral-950/40 p-3">
          <div className="mb-2 flex items-center justify-between">
            <div className="text-sm font-medium text-neutral-200">{editing ? `编辑：${form.name || '未命名'}` : '添加一个 AI'}</div>
            {editing && (
              <button
                type="button"
                onClick={() => setForm(EMPTY_FORM)}
                className="rounded px-1.5 py-0.5 text-xs text-neutral-400 hover:bg-neutral-800 hover:text-neutral-100"
              >
                取消编辑
              </button>
            )}
          </div>

          {!editing && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {PRESETS.map((p) => (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => onPresetChange(p.key)}
                  className={cls(
                    'rounded-md px-2 py-1 text-[11px] transition-colors',
                    form.preset === p.key
                      ? 'bg-brand-500/20 text-brand-200 ring-1 ring-brand-400/40'
                      : 'bg-neutral-800/70 text-neutral-300 hover:bg-neutral-800',
                  )}
                >
                  {p.label}
                </button>
              ))}
            </div>
          )}

          <div className="grid gap-2 md:grid-cols-2">
            <Field label="名称（自己起，方便区分）">
              <input
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                placeholder="例如 DeepSeek / 我自己的 Kimi"
                className="w-full rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1.5 text-[13px] outline-none placeholder:text-neutral-600 focus:border-brand-400/60"
              />
            </Field>
            <Field label="模型名">
              <input
                value={form.model}
                onChange={(e) => setForm((f) => ({ ...f, model: e.target.value }))}
                placeholder="例如 deepseek-v4-pro"
                className="w-full rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1.5 text-[13px] outline-none placeholder:text-neutral-600 focus:border-brand-400/60"
              />
            </Field>
            <Field label="Base URL（OpenAI 兼容，末尾不用加 /chat/completions）" wide>
              <input
                value={form.base_url}
                onChange={(e) => setForm((f) => ({ ...f, base_url: e.target.value }))}
                placeholder="https://api.deepseek.com"
                className="w-full rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1.5 text-[13px] outline-none placeholder:text-neutral-600 focus:border-brand-400/60"
              />
            </Field>
            <Field label={editing ? 'API Key（留空 = 不修改原来的 Key）' : 'API Key（本地 Ollama 之类不需要 Key 可留空）'} wide>
              <input
                type="password"
                autoComplete="off"
                value={form.api_key}
                onChange={(e) => setForm((f) => ({ ...f, api_key: e.target.value }))}
                placeholder={editing ? '留空则保持原 Key 不变' : 'sk-...'}
                className="w-full rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1.5 text-[13px] outline-none placeholder:text-neutral-600 focus:border-brand-400/60"
              />
            </Field>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-3">
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-neutral-300">
              <input
                type="checkbox"
                checked={form.is_default}
                onChange={(e) => setForm((f) => ({ ...f, is_default: e.target.checked }))}
                className="h-3.5 w-3.5 accent-brand-500"
              />
              设为默认 AI
            </label>
            <button
              type="button"
              onClick={() => void submit()}
              disabled={busy}
              className="ml-auto rounded-md bg-action-500 px-3.5 py-1.5 text-xs font-medium text-on-action transition-colors hover:bg-action-400 disabled:opacity-50"
            >
              {busy ? '保存中…' : editing ? '保存修改' : '添加'}
            </button>
          </div>
        </div>

        <p className="mt-3 text-[11px] leading-relaxed text-neutral-600">
          Key 只保存在本机 data/app.db 里，页面和接口都只显示末 4 位（如 sk-…cdef），不会明文回传；仅本机局域网自用，别把 8010 端口暴露到公网。
        </p>
      </div>
    </div>
  )
}

function Field({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) {
  return (
    <label className={cls('block', wide && 'md:col-span-2')}>
      <span className="mb-1 block text-[11px] text-neutral-500">{label}</span>
      {children}
    </label>
  )
}

function SmallBtn({
  children,
  onClick,
  disabled,
  tone = 'default',
}: {
  children: ReactNode
  onClick: () => void
  disabled?: boolean
  tone?: 'default' | 'danger'
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cls(
        'rounded px-1.5 py-0.5 text-[11px] transition-colors disabled:opacity-40',
        tone === 'danger'
          ? 'text-rose-300 hover:bg-rose-500/10'
          : 'text-neutral-300 hover:bg-neutral-800 hover:text-neutral-100',
      )}
    >
      {children}
    </button>
  )
}
