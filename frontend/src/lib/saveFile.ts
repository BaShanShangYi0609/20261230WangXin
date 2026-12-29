// 保存文件：优先用浏览器「另存为」对话框让用户自己选保存位置（Chrome / Edge 桌面端支持），
// 不支持的环境（手机浏览器、局域网 http 等非安全上下文）回退成普通下载，存到默认下载目录。

type SaveResult = 'picker' | 'cancelled' | 'download' | 'failed'

// Chrome 的 File System Access API 不在标准 DOM 类型里，这里自己声明最小可用形态
interface WritableLike {
  write: (data: Blob) => Promise<void>
  close: () => Promise<void>
}
interface FileHandleLike {
  createWritable: () => Promise<WritableLike>
}
interface PickerWindow {
  showSaveFilePicker?: (this: Window, opts: {
    suggestedName?: string
    types?: { description: string; accept: Record<string, string[]> }[]
  }) => Promise<FileHandleLike>
}

export async function saveBlob(filename: string, blob: Blob, mime: string, ext: string, label: string): Promise<SaveResult> {
  const picker = (window as unknown as PickerWindow).showSaveFilePicker

  if (typeof picker === 'function' && window.isSecureContext) {
    try {
      // showSaveFilePicker 是 window 的方法，直接调用保存下来的函数引用会丢失 this，
      // 浏览器会抛 Illegal invocation。必须显式以 window 作为接收者。
      const handle = await picker.call(window, {
        suggestedName: filename,
        types: [{ description: label, accept: { [mime]: [ext] } }],
      })
      const writable = await handle.createWritable()
      await writable.write(blob)
      await writable.close()
      return 'picker'
    } catch (e) {
      // 用户点了「取消」
      if (e instanceof DOMException && e.name === 'AbortError') return 'cancelled'
      // 选好位置后写入失败等异常要如实告诉用户，不能悄悄去下载目录另存一份。
      throw e
    }
  }

  try {
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1500)
    return 'download'
  } catch {
    return 'failed'
  }
}
