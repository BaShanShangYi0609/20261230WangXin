// 前端渲染 Mermaid：动态 import mermaid（首次用到时才加载，约几百 KB 的 chunk），
// 用 mermaid.render 把源码画成 SVG 字符串，交给 React 塞进容器里。

type MermaidModule = typeof import('mermaid')

let mermaidMod: MermaidModule | null = null
let loading: Promise<void> | null = null
let renderSeq = 0

async function ensureMermaid(): Promise<MermaidModule> {
  if (mermaidMod) return mermaidMod
  if (!loading) {
    loading = import('mermaid')
      .then((mod) => {
        mod.default.initialize({
          startOnLoad: false,
          securityLevel: 'strict',
          theme: 'neutral',
          fontFamily: '"Microsoft YaHei", "PingFang SC", sans-serif',
        })
        mermaidMod = mod
      })
      .catch((e) => {
        // 资源没拉到（最常见是刚重启前端服务/缓存过期）：清掉失败状态，让下次调用可以重试
        loading = null
        throw new Error(`流程图组件 mermaid 没加载出来（刷新页面可恢复）：${e instanceof Error ? e.message : String(e)}`)
      })
  }
  await loading
  if (!mermaidMod) throw new Error('mermaid 加载失败')
  return mermaidMod
}

// 流程图（蓝色系）与时序图（粉紫系）用两套不同的 mermaid 主题变量，视觉风格分开
const FLOWCHART_THEME_VARS = {
  primaryColor: '#e0f2fe',
  primaryTextColor: '#0c4a6e',
  primaryBorderColor: '#0284c7',
  lineColor: '#0369a1',
  secondaryColor: '#fef3c7',
  tertiaryColor: '#f0f9ff',
  clusterBkg: '#f0f9ff',
  clusterBorder: '#7dd3fc',
  edgeLabelBackground: '#ffffff',
}

const SEQUENCE_THEME_VARS = {
  primaryColor: '#fce7f3',
  primaryTextColor: '#831843',
  primaryBorderColor: '#db2777',
  lineColor: '#be185d',
  secondaryColor: '#ede9fe',
  tertiaryColor: '#fdf2f8',
  actorBkg: '#ede9fe',
  actorBorder: '#7c3aed',
  actorTextColor: '#4c1d95',
  actorLineColor: '#a78bfa',
  signalColor: '#be185d',
  signalTextColor: '#831843',
  labelBoxBkgColor: '#fce7f3',
  labelBoxBorderColor: '#db2777',
  labelTextColor: '#831843',
  noteBkgColor: '#fef9c3',
  noteBorderColor: '#eab308',
  noteTextColor: '#713f12',
  activationBkgColor: '#fbcfe8',
  activationBorderColor: '#db2777',
  sequenceNumberColor: '#ffffff',
}

export interface MermaidRenderResult {
  svg: string
  error: string
}

export async function renderMermaid(
  source: string,
  kind: 'flowchart' | 'sequence' = 'flowchart',
): Promise<MermaidRenderResult> {
  const code = (source || '').trim()
  if (!code) return { svg: '', error: '' }
  const mod = await ensureMermaid()
  // 每次渲染前按图种类重置主题，保证同一页面里流程图 / 时序图风格各不相同
  mod.default.initialize({
    startOnLoad: false,
    securityLevel: 'strict',
    theme: 'base',
    themeVariables: kind === 'sequence' ? SEQUENCE_THEME_VARS : FLOWCHART_THEME_VARS,
    fontFamily: '"Microsoft YaHei", "PingFang SC", sans-serif',
  })
  const id = `mmd-${Date.now()}-${renderSeq++}`
  try {
    const { svg } = await mod.default.render(id, code)
    return { svg, error: '' }
  } catch (e) {
    // 语法错误时 mermaid 可能在 body 里留下临时节点 / 错误图，清理掉
    document.getElementById(id)?.remove()
    document.getElementById(`d${id}`)?.remove()
    const msg = e instanceof Error ? e.message : String(e)
    return { svg: '', error: msg.split('\n').slice(0, 3).join(' ').slice(0, 300) }
  }
}
