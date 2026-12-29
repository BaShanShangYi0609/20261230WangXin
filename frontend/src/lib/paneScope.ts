import { createContext, useContext } from 'react'

/** 拆分工作区时，让弹窗只在所属分栏内遮罩并居中，而不是横跨整个窗口。 */
export const PaneScopeContext = createContext(false)

export function usePaneScopedOverlay(): boolean {
  return useContext(PaneScopeContext)
}
