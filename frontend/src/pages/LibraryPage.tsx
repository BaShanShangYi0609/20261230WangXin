import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { DocumentOut, DocType } from '../api/types'
import { DOC_TYPE_LABEL } from '../api/types'
import UploadZone from '../components/UploadZone'
import AiSettingsDialog from '../components/AiSettingsDialog'
import SettingsPanel from '../components/SettingsPanel'
import { useToast } from '../components/Toast'
import { cls } from '../lib/cls'

const TYPE_BADGE: Record<DocType, string> = {
  docx: 'bg-emerald-500/15 text-emerald-300 ring-emerald-400/25',
  pptx: 'bg-brand-500/15 text-brand-200 ring-brand-400/25',
  pdf: 'bg-rose-500/15 text-rose-300 ring-rose-400/25',
  image: 'bg-sky-500/15 text-sky-300 ring-sky-400/25',
  code: 'bg-violet-500/15 text-violet-300 ring-violet-400/25',
}

function fmtTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

export default function LibraryPage() {
  const qc = useQueryClient()
  const toast = useToast()
  const [deletingId, setDeletingId] = useState<number | null>(null)
  const [aiOpen, setAiOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)

  const docsQ = useQuery({ queryKey: ['documents'], queryFn: api.listDocuments })

  const delMut = useMutation({
    mutationFn: (id: number) => api.deleteDocument(id),
    onMutate: (id) => setDeletingId(id),
    onSuccess: () => {
      toast.push('已删除资料', 'ok')
      void qc.invalidateQueries({ queryKey: ['documents'] })
    },
    onError: (e) => toast.push(e instanceof Error ? e.message : '删除失败', 'err'),
    onSettled: () => setDeletingId(null),
  })

  function onDelete(doc: DocumentOut) {
    if (
      window.confirm(
        `删除「${doc.filename}」？\n文档、节点、原文笔记、知识树和相关导出缓存会一起删除，原文件副本也会删除。此操作不可恢复。`,
      )
    ) {
      delMut.mutate(doc.id)
    }
  }

  return (
    <div className="min-h-full bg-neutral-950/80 text-neutral-100">
      <div className="mx-auto w-full max-w-6xl px-4 pb-20 pt-6 md:px-6 md:pt-10">
        <header className="mb-6 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold tracking-tight md:text-2xl">解析文件</h1>
            <p className="mt-1 text-xs text-neutral-500 md:text-sm">
              上传 Word / PPT / PDF / 图片 → 自动解析成知识树 → 点节点定位到原文并高亮
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
            <span className="mr-1 text-xs text-neutral-500">{docsQ.data ? `共 ${docsQ.data.total} 份资料` : ''}</span>
            <button
              type="button"
              onClick={() => setAiOpen(true)}
              className="rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-300 transition-colors hover:border-neutral-500 hover:text-neutral-100"
            >
              AI 配置
            </button>
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              className="inline-flex items-center gap-1 rounded-md border border-brand-400/50 bg-brand-500/10 px-2.5 py-1 text-xs font-medium text-brand-200 transition-colors hover:border-brand-400 hover:bg-brand-500/20"
            >
              <span aria-hidden="true">⚙</span> 设置
            </button>
          </div>
        </header>

          <main className="min-w-0">
            <UploadZone />

            <section className="mt-8">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-sm font-medium text-neutral-300">资料库</h2>
                {docsQ.isFetching && <span className="text-xs text-neutral-500">刷新中…</span>}
              </div>

              {docsQ.isLoading && <div className="py-8 text-center text-sm text-neutral-500">加载中…</div>}

              {docsQ.error && (
                <div className="rounded-lg bg-rose-500/10 px-3 py-2 text-sm text-rose-200 ring-1 ring-rose-400/25">
                  {docsQ.error instanceof Error ? docsQ.error.message : '加载失败'}
                </div>
              )}

              {docsQ.data && docsQ.data.items.length === 0 && (
                <div className="rounded-xl border border-neutral-800 px-4 py-10 text-center text-sm text-neutral-500">
                  还没有资料，先上传一份试试
                </div>
              )}

              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {docsQ.data?.items.map((doc) => (
                  <div
                    key={doc.id}
                    className="group relative flex flex-col rounded-xl border border-neutral-800 bg-neutral-900/50 p-4 transition-colors hover:border-neutral-700 hover:bg-neutral-900"
                  >
                    <Link to={`/doc/${doc.id}`} className="min-w-0 flex-1">
                      <div className="flex items-start gap-2">
                        <span
                          className={cls(
                            'mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium ring-1',
                            TYPE_BADGE[doc.doc_type] ?? TYPE_BADGE.docx,
                          )}
                        >
                          {DOC_TYPE_LABEL[doc.doc_type] ?? doc.doc_type}
                        </span>
                        <div className="min-w-0 flex-1 break-words text-[15px] font-medium leading-snug text-neutral-100 group-hover:text-neutral-50">
                          {doc.filename}
                        </div>
                      </div>
                      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-neutral-500">
                        <span>{doc.node_count} 个节点</span>
                        {doc.page_count != null && <span>{doc.page_count} 页/段</span>}
                        <span>{fmtSize(doc.file_size)}</span>
                        <span>{fmtTime(doc.uploaded_at)}</span>
                      </div>
                      {doc.parse_status !== 'done' && (
                        <div className="mt-2 text-xs text-rose-300">解析状态：{doc.parse_status}</div>
                      )}
                    </Link>
                    <div className="mt-3 flex items-center justify-between gap-2 border-t border-neutral-800/80 pt-2">
                      <span className="text-[10px] text-neutral-600">资料 #{doc.id}</span>
                      <button
                        type="button"
                        onClick={() => onDelete(doc)}
                        disabled={deletingId === doc.id}
                        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-rose-300 ring-1 ring-rose-400/30 transition-colors hover:bg-rose-500/15 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <span aria-hidden="true">🗑</span>
                        {deletingId === doc.id ? '删除中…' : '删除资料'}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </main>
      </div>

      {settingsOpen && (
        <div
          className="fixed inset-0 z-[80] flex justify-end bg-black/60 p-3"
          onClick={() => setSettingsOpen(false)}
        >
          <div
            className="h-full max-h-full w-full max-w-[400px] overflow-y-auto rounded-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <SettingsPanel
              onClose={() => setSettingsOpen(false)}
            />
          </div>
        </div>
      )}

      {aiOpen && <AiSettingsDialog open onClose={() => setAiOpen(false)} />}
    </div>
  )
}
