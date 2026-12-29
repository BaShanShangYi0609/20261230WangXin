import { useCallback, useEffect, useRef, useState } from 'react'

export interface AutosaveOptions {
  silent?: boolean
}

interface AutosaveArgs<T> {
  /** 当前记录 id；新建型面板（流程图）在还没有记录时为 null。 */
  id: number | null
  value: T
  equals: (a: T, b: T) => boolean
  /** 保存一个快照，返回服务端记录 id。同一时间只会执行一个保存任务。 */
  persist: (id: number | null, snapshot: T) => Promise<number | null>
  delay?: number
  canSave?: (snapshot: T) => boolean
  onSaved?: (options: AutosaveOptions) => void
  onError?: (error: unknown) => void
}

/**
 * 串行、可追平的自动保存。
 *
 * - 保存期间继续输入：拿到响应后不直接清 dirty，而是继续保存最新值，直到服务端追上本地。
 * - 切记录/刷新/关闭：保留未保存标记；组件卸载前会发起最后一次保存，关闭页面会弹出确认。
 * - 新建记录（id 为 null 的流程图）返回新 id 后，后续追平保存会复用这个 id，不会重复建图。
 */
export function useAutosaveDraft<T>({
  id,
  value,
  equals,
  persist,
  delay = 900,
  canSave,
  onSaved,
  onError,
}: AutosaveArgs<T>) {
  const [dirty, setDirtyState] = useState(false)
  const [saving, setSavingState] = useState(false)
  const [savedAt, setSavedAt] = useState('')

  const idRef = useRef<number | null>(id)
  idRef.current = id
  const valueRef = useRef(value)
  valueRef.current = value
  const persistRef = useRef(persist)
  persistRef.current = persist
  const equalsRef = useRef(equals)
  equalsRef.current = equals
  const canSaveRef = useRef(canSave)
  canSaveRef.current = canSave
  const onSavedRef = useRef(onSaved)
  onSavedRef.current = onSaved
  const onErrorRef = useRef(onError)
  onErrorRef.current = onError

  const dirtyRef = useRef(false)
  const epochRef = useRef(0)
  const inFlightRef = useRef<Promise<void> | null>(null)

  const markEdited = useCallback(() => {
    dirtyRef.current = true
    setDirtyState(true)
  }, [])

  /** 装入另一份记录/新建记录/删除后调用：丢弃旧任务的反馈，重置状态。 */
  const reset = useCallback(() => {
    epochRef.current += 1
    inFlightRef.current = null
    dirtyRef.current = false
    setDirtyState(false)
    setSavingState(false)
    setSavedAt('')
  }, [])

  const save = useCallback(async (options?: AutosaveOptions): Promise<void> => {
    while (true) {
      const existing = inFlightRef.current
      if (existing) {
        await existing
        if (!dirtyRef.current) return
        continue
      }
      if (!dirtyRef.current) return
      if (canSaveRef.current && !canSaveRef.current(valueRef.current)) return

      const epoch = epochRef.current
      let targetId = idRef.current
      setSavingState(true)
      const job = (async () => {
        try {
          while (true) {
            if (epochRef.current !== epoch) return
            if (!dirtyRef.current) break
            const snapshot = valueRef.current
            if (canSaveRef.current && !canSaveRef.current(snapshot)) break
            const savedId = await persistRef.current(targetId, snapshot)
            if (epochRef.current !== epoch) return
            if (targetId == null) {
              if (savedId == null) throw new Error('保存后没有返回记录编号')
              targetId = savedId
              idRef.current = savedId
            }
            if (idRef.current !== targetId) return
            if (!equalsRef.current(snapshot, valueRef.current)) continue
            dirtyRef.current = false
            setDirtyState(false)
            setSavedAt(new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' }))
            onSavedRef.current?.(options ?? {})
            break
          }
        } catch (error) {
          if (epochRef.current === epoch) onErrorRef.current?.(error)
          throw error
        }
      })()
      inFlightRef.current = job
      const settle = () => {
        if (inFlightRef.current !== job) return
        inFlightRef.current = null
        if (epochRef.current === epoch) setSavingState(false)
      }
      void job.then(settle, settle)
      await job
      return
    }
  }, [])

  // 停笔后自动保存；value 每次编辑都会变化，所以输入期间会重新计时。
  useEffect(() => {
    if (!dirty) return
    if (canSaveRef.current && !canSaveRef.current(value)) return
    const timer = window.setTimeout(() => {
      void save({ silent: true }).catch(() => undefined)
    }, delay)
    return () => window.clearTimeout(timer)
  }, [dirty, value, delay, save])

  // 关闭标签页/刷新前提醒有尚未落盘的内容。
  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!dirtyRef.current && !inFlightRef.current) return
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [])

  // 在应用内切页面导致面板卸载时，把最后的改动发出去（不再更新已卸载组件的状态）。
  useEffect(() => {
    return () => {
      if (dirtyRef.current || inFlightRef.current) {
        void save({ silent: true }).catch(() => undefined)
      }
    }
  }, [save])

  return { dirty, saving, savedAt, markEdited, reset, save }
}
