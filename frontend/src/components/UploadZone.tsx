import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent, DragEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { cls } from '../lib/cls'
import { useToast } from './Toast'

const ACCEPT =
  '.docx,.pptx,.pdf,.png,.jpg,.jpeg,.webp,.bmp,' +
  '.c,.h,.cpp,.cc,.cxx,.hpp,.hh,.ino,.pde,.py,.js,.jsx,.ts,.tsx,.vue,.java,.kt,.cs,.go,.rs,.rb,.php,.swift,.lua,.sh,.ps1,.bat,.sql,.html,.css,.json,.yaml,.yml,.toml,.ini,.xml,.md,.txt'

// 与后端 storage.py 的 CODE_EXTS / IGNORED_DIRS 保持一致（前端先过滤一遍，避免把 node_modules 传上去）
const CODE_EXTS = new Set([
  '.c', '.h', '.cpp', '.cc', '.cxx', '.hpp', '.hh', '.hxx', '.ino', '.pde',
  '.py', '.pyw', '.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs', '.vue', '.svelte',
  '.java', '.kt', '.kts', '.cs', '.go', '.rs', '.rb', '.php', '.swift', '.m', '.mm',
  '.lua', '.r', '.pl', '.sh', '.bash', '.zsh', '.ps1', '.bat', '.cmd',
  '.sql', '.html', '.htm', '.css', '.scss', '.sass', '.less',
  '.json', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.conf', '.xml',
  '.md', '.txt', '.cmake', '.gradle', '.properties', '.example',
])
const CODE_FILENAMES = new Set([
  'makefile', 'dockerfile', 'cmakelists.txt', 'platformio.ini', '.gitignore',
  '.editorconfig', 'requirements.txt', 'package.json', 'tsconfig.json',
])
const IGNORED_DIRS = new Set([
  '.git', '.svn', '.hg', '.idea', '.vscode', 'node_modules', '__pycache__',
  '.venv', 'venv', 'env', '.pytest_cache', '.cache', 'dist', 'build', 'out',
  'target', '.next', '.nuxt', 'coverage', 'bin', 'obj', '.mypy_cache',
])
const MAX_FILES = 300
const MAX_FILE_BYTES = 512 * 1024
// 与后端 storage.py 一致：.env / .env.local / prod.env 等可能含密钥，上传和发送给 AI 前都跳过。
const ENV_FILE_RE = /\.env(?:\.|$)/i

function isCodePath(path: string): boolean {
  const parts = path.replace(/\\/g, '/').split('/').filter(Boolean)
  if (!parts.length) return false
  if (parts.slice(0, -1).some((p) => IGNORED_DIRS.has(p))) return false
  const name = parts[parts.length - 1].toLowerCase()
  if (ENV_FILE_RE.test(name)) return false
  if (CODE_FILENAMES.has(name)) return true
  const dot = name.lastIndexOf('.')
  return dot >= 0 && CODE_EXTS.has(name.slice(dot))
}

interface PickedFile {
  file: File
  path: string
}

interface PendingFolder {
  id: string
  name: string
  items: PickedFile[]
  skippedBig: number
  skippedEnv: number
  truncated: boolean
}

// 上传区：拆成左右两个独立的框 —— 「上传文件」（单个文档/图片/代码文件，可拖拽）和「上传文件夹」（整个代码项目）
export default function UploadZone() {
  const inputRef = useRef<HTMLInputElement>(null)
  const folderInputRef = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [uploadingFolder, setUploadingFolder] = useState(false)
  const [pendingFolders, setPendingFolders] = useState<PendingFolder[]>([])
  const qc = useQueryClient()
  const toast = useToast()
  const navigate = useNavigate()

  // React 的类型里没有 webkitdirectory，这里用原生属性挂上（选文件夹的关键）
  useEffect(() => {
    const el = folderInputRef.current
    if (!el) return
    el.setAttribute('webkitdirectory', '')
    el.setAttribute('directory', '')
    el.setAttribute('multiple', '')
  }, [])

  const busy = uploading || uploadingFolder

  async function handleFiles(files: FileList | File[] | null) {
    const file = files ? Array.from(files)[0] : undefined
    if (!file || busy) return
    setUploading(true)
    try {
      const doc = await api.uploadDocument(file)
      toast.push('上传成功，已解析并生成知识树', 'ok')
      await qc.invalidateQueries({ queryKey: ['documents'] })
      navigate(`/doc/${doc.id}`)
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '上传失败', 'err')
    } finally {
      setUploading(false)
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  // 浏览器一次目录选择只能拿到一个文件夹；这里把连续选择的多个文件夹先加入待上传列表。
  function handleFolder(files: FileList | null) {
    const all = files ? Array.from(files) : []
    if (folderInputRef.current) folderInputRef.current.value = ''
    if (!all.length || busy) return
    const already = pendingFolders.reduce((sum, folder) => sum + folder.items.length, 0)
    const room = Math.max(0, MAX_FILES - already)
    if (room === 0) {
      toast.push(`一次最多上传 ${MAX_FILES} 个代码 / 文本文件，请先上传当前列表中的文件夹`, 'err')
      return
    }
    const items: PickedFile[] = []
    let skippedBig = 0
    let skippedEnv = 0
    let truncated = false
    for (const f of all) {
      const path = (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name
      if (ENV_FILE_RE.test(f.name)) {
        skippedEnv += 1
        continue
      }
      if (!isCodePath(path)) continue
      if (f.size > MAX_FILE_BYTES) {
        skippedBig += 1
        continue
      }
      if (items.length >= room) {
        truncated = true
        continue
      }
      items.push({ file: f, path })
    }
    if (!items.length) {
      toast.push(
        skippedEnv > 0
          ? `为避免把密钥发给 AI，已跳过 ${skippedEnv} 个 .env 环境配置文件；没有其它可查看的代码 / 文本文件`
          : '文件夹里没有找到可查看的代码 / 文本文件（会自动跳过 node_modules、.git 等目录）',
        'err',
      )
      return
    }
    const folderName = items[0].path.split('/')[0] || '代码项目'
    const pending: PendingFolder = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
      name: folderName,
      items,
      skippedBig,
      skippedEnv,
      truncated,
    }
    setPendingFolders((prev) => [...prev, pending])
    const warnings: string[] = []
    if (skippedEnv > 0) warnings.push(`跳过 ${skippedEnv} 个 .env 环境配置文件`)
    if (skippedBig > 0) warnings.push(`跳过 ${skippedBig} 个超过 512KB 的大文件`)
    if (truncated) warnings.push(`超过一次最多 ${MAX_FILES} 个文件的限制，后面的文件已忽略`)
    toast.push(
      `已添加文件夹「${folderName}」：${items.length} 个文件${warnings.length ? `（已${warnings.join('，已')}）` : ''}；可继续添加其它文件夹，最后点“开始上传”`,
      'ok',
    )
  }

  async function uploadQueuedFolders() {
    if (!pendingFolders.length || busy) return
    const folders = pendingFolders
    let items: PickedFile[]
    let folderName: string
    if (folders.length === 1) {
      folderName = folders[0].name || '代码项目'
      items = folders[0].items
    } else {
      // 多个文件夹作为一个代码项目上传：保留各自顶层目录；同名文件夹自动加序号避免路径冲突。
      items = []
      const usedNames = new Set<string>()
      for (const folder of folders) {
        const base = folder.name || '文件夹'
        let root = base
        let n = 1
        while (usedNames.has(root)) {
          n += 1
          root = `${base} (${n})`
        }
        usedNames.add(root)
        for (const it of folder.items) {
          const rel = it.path.replace(/\\/g, '/').split('/').slice(1).join('/') || it.file.name
          items.push({ file: it.file, path: `${root}/${rel}` })
        }
      }
      const names = folders.map((f) => f.name || '文件夹')
      folderName = names.length <= 2 ? names.join(' + ') : `${names[0]} 等 ${names.length} 个文件夹`
    }
    setUploadingFolder(true)
    try {
      const doc = await api.uploadFolder(folderName, items)
      const skippedEnv = folders.reduce((s, f) => s + f.skippedEnv, 0)
      const skippedBig = folders.reduce((s, f) => s + f.skippedBig, 0)
      const truncated = folders.some((f) => f.truncated)
      const skipped: string[] = []
      if (skippedEnv > 0) skipped.push(`跳过 ${skippedEnv} 个 .env 环境配置文件`)
      if (skippedBig > 0) skipped.push(`跳过 ${skippedBig} 个超过 512KB 的大文件`)
      if (truncated) skipped.push('部分文件超过单次数量上限')
      const extra = skipped.length > 0 ? `（已${skipped.join('，已')}）` : ''
      toast.push(
        folders.length === 1
          ? `文件夹上传成功：${items.length} 个文件${extra}`
          : `${folders.length} 个文件夹上传成功：共 ${items.length} 个文件${extra}`,
        'ok',
      )
      setPendingFolders([])
      await qc.invalidateQueries({ queryKey: ['documents'] })
      navigate(`/doc/${doc.id}`)
    } catch (e) {
      toast.push(e instanceof Error ? e.message : '文件夹上传失败', 'err')
    } finally {
      setUploadingFolder(false)
    }
  }

  function onInputChange(e: ChangeEvent<HTMLInputElement>) {
    void handleFiles(e.target.files)
  }

  function onFolderChange(e: ChangeEvent<HTMLInputElement>) {
    handleFolder(e.target.files)
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault()
    setDrag(false)
    void handleFiles(e.dataTransfer.files)
  }

  return (
    <div className="space-y-3">
      <div className="grid gap-3 md:grid-cols-2">
      {/* 框 1：单文件 */}
      <div
        role="button"
        tabIndex={0}
        onClick={() => !busy && inputRef.current?.click()}
        onKeyDown={(e) => {
          if ((e.key === 'Enter' || e.key === ' ') && !busy) {
            e.preventDefault()
            inputRef.current?.click()
          }
        }}
        onDragOver={(e) => {
          e.preventDefault()
          setDrag(true)
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        className={cls(
          'flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed px-4 py-7 text-center transition-colors',
          drag ? 'border-brand-400 bg-brand-500/10' : 'border-neutral-700 bg-neutral-900/40 hover:border-neutral-600 hover:bg-neutral-900',
          busy && 'cursor-wait opacity-70',
        )}
      >
        <input ref={inputRef} type="file" accept={ACCEPT} className="hidden" onChange={onInputChange} />
        <div className="text-sm font-medium text-neutral-200">
          {uploading ? '正在上传并解析…' : '上传文件'}
        </div>
        <div className="mt-1.5 text-xs leading-5 text-neutral-500">
          点击选择文件，或把文件拖到这里
          <br />
          支持 Word / PPT / PDF / 图片，也支持单个代码文件；不超过 50 MB
        </div>
      </div>

      {/* 框 2：代码文件夹 */}
      <div
        role="button"
        tabIndex={0}
        onClick={() => !busy && folderInputRef.current?.click()}
        onKeyDown={(e) => {
          if ((e.key === 'Enter' || e.key === ' ') && !busy) {
            e.preventDefault()
            folderInputRef.current?.click()
          }
        }}
        className={cls(
          'flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed px-4 py-7 text-center transition-colors',
          drag ? 'border-brand-400 bg-brand-500/10' : 'border-neutral-700 bg-neutral-900/40 hover:border-neutral-600 hover:bg-neutral-900',
          busy && 'cursor-wait opacity-70',
        )}
      >
        <input ref={folderInputRef} type="file" className="hidden" onChange={onFolderChange} />
        <div className="text-sm font-medium text-neutral-200">
          {uploadingFolder
            ? `正在上传并解析 ${pendingFolders.length} 个文件夹…`
            : pendingFolders.length > 0
              ? `添加文件夹（已选 ${pendingFolders.length} 个）`
              : '添加文件夹（支持多个）'}
        </div>
        <div className="mt-1.5 text-xs leading-5 text-neutral-500">
          点击选择本地代码文件夹，可连续选择多个一起上传
          <br />
          保留目录结构，自动跳过 node_modules / .git / 构建产物，单文件 ≤ 512 KB；一次最多 300 个文件
        </div>
      </div>
      </div>

      {pendingFolders.length > 0 && (
        <section className="rounded-xl border border-neutral-700 bg-neutral-900/50 p-3 text-neutral-300">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs">
              <span className="font-medium text-neutral-100">待上传文件夹</span>
              <span className="ml-2 text-neutral-400">
                {pendingFolders.length} 个 · 共 {pendingFolders.reduce((sum, f) => sum + f.items.length, 0)} 个代码 / 文本文件
              </span>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={busy}
                onClick={() => setPendingFolders([])}
                className="h-8 rounded-md border border-neutral-700 px-2.5 text-xs text-neutral-300 hover:bg-neutral-800 disabled:opacity-50"
              >
                清空
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void uploadQueuedFolders()}
                className="h-8 rounded-md bg-action-500 px-3 text-xs font-medium text-on-action hover:bg-action-400 disabled:opacity-50"
              >
                {uploadingFolder ? '正在上传并解析…' : `开始上传 ${pendingFolders.length} 个文件夹`}
              </button>
            </div>
          </div>
          <ul className="mt-2 space-y-1.5">
            {pendingFolders.map((folder) => (
              <li key={folder.id} className="flex items-center gap-2 rounded-lg border border-neutral-800 bg-neutral-950/50 px-2.5 py-2 text-xs">
                <span aria-hidden="true" className="text-sm text-brand-300">▸</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium text-neutral-100">{folder.name}</span>
                  <span className="mt-0.5 block text-[11px] text-neutral-500">
                    {folder.items.length} 个文件
                    {folder.skippedEnv > 0 ? ` · 跳过 ${folder.skippedEnv} 个 .env` : ''}
                    {folder.skippedBig > 0 ? ` · 跳过 ${folder.skippedBig} 个大文件` : ''}
                    {folder.truncated ? ' · 超出 300 个文件上限，已忽略后面的文件' : ''}
                  </span>
                </span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setPendingFolders((prev) => prev.filter((f) => f.id !== folder.id))}
                  title={`移除文件夹「${folder.name}」`}
                  aria-label={`移除文件夹「${folder.name}」`}
                  className="shrink-0 rounded px-1.5 py-1 text-neutral-400 hover:bg-neutral-800 hover:text-rose-300 disabled:opacity-50"
                >
                  移除
                </button>
              </li>
            ))}
          </ul>
          <div className="mt-2 text-[11px] leading-5 text-neutral-500">
            可继续点击上方「添加文件夹」追加；上传时这些文件夹会合并为一个代码项目，目录里保留各自的顶层名称。
          </div>
        </section>
      )}
    </div>
  )
}
