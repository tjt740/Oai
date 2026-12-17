export const SOCKS5_PLACEHOLDER = 'socks5://user:pass@127.0.0.1:1080'

function endpoint(value: string) {
  const raw = value.trim()
  if (!/^(?:socks5h?|https?):\/\/[^/\\\s?#]+\/?$/i.test(raw)) return null
  try {
    const url = new URL(raw)
    if (!url.host || url.host.includes('%')) return null
    return url
  }
  catch {
    return null
  }
}

export function isProxyUrl(value: string): boolean {
  return Boolean(endpoint(value))
}

// Never echo malformed input. It can still contain a password.
export function proxyDisplayUrl(value: string): string {
  if (!value.trim()) return ''
  const url = endpoint(value)
  return url ? `${url.protocol}//${url.host}` : '自定义代理'
}

export function canRememberProxy(value: string): boolean {
  const url = endpoint(value)
  return !!url && !url.username && !url.password && !value.includes('@')
}

export function hideLinks(message: string): string {
  return message.replace(/(?:socks5h?|https?):\/\/\S+/gi, '[链接已隐藏]')
}
