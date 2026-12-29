// 拼 className 的小函数：cls('a', cond && 'b')
export function cls(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ')
}
