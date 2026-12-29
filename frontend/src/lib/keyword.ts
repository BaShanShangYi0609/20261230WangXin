// 「原文 / 相关知识点定位」用的关键词提取：把树节点的文字变成几个可从长到短尝试的搜索词。
export function cleanNodeText(raw: string): string {
  return (raw || '')
    .replace(/\*\*/g, '')
    .replace(/`/g, '')
    .replace(/<[^>]+>/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

export function keywordCandidates(raw: string): string[] {
  const t = cleanNodeText(raw)
  if (!t) return []
  const out: string[] = []
  const push = (s: string) => {
    const v = s.trim()
    if (v.length >= 2 && !out.includes(v)) out.push(v)
  }
  push(t)
  // 去掉「作用：/类比：/核心本质：」这类小前缀
  const stripped = t.replace(/^[^：:]{1,10}[：:]\s*/, '')
  push(stripped)
  // 按中文标点切成小句，取最长的两句当候选（长句不容易撞车）
  const base = stripped || t
  const clauses = base
    .split(/[，。；;、（）()【】[\]：:/／→\s]+/)
    .map((s) => s.trim())
    .filter((s) => s.length >= 4)
  clauses.sort((a, b) => b.length - a.length)
  for (const c of clauses.slice(0, 3)) push(c.slice(0, 24))
  if (t.length > 16) push(t.slice(0, 16))
  return out
}
