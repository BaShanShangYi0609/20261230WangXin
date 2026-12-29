// 三类生成（相关知识点 / 流程图 / 知识树）的自定义要求：按文档 + 类型存到 localStorage
export type GenKind = 'textbook' | 'diagram' | 'tree'

const KEY = 'wl:genReq'
type Store = Partial<Record<string, string>>

function readStore(): Store {
  try {
    const raw = localStorage.getItem(KEY)
    return raw ? (JSON.parse(raw) as Store) : {}
  } catch {
    return {}
  }
}

export function loadGenRequirement(docId: number, kind: GenKind): string {
  const store = readStore()
  return store[`${docId}:${kind}`] ?? ''
}

export function saveGenRequirement(docId: number, kind: GenKind, text: string): void {
  try {
    const store = readStore()
    const key = `${docId}:${kind}`
    if (text.trim()) store[key] = text
    else delete store[key]
    localStorage.setItem(KEY, JSON.stringify(store))
  } catch {
    /* 存不了就只在内存里用，不影响功能 */
  }
}

export function requirementPayload(text: string): string | undefined {
  const v = (text || '').trim()
  return v || undefined
}
