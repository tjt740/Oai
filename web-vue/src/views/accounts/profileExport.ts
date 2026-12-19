// Filter a user-provided document locally. Only the email is used for matching.
// Keep the rest of each original line or JSON object opaque.
export function originalRows(source: string, emails: string[]) {
  const json = source.trimStart().startsWith('[')
  const wanted = new Set(emails.map(email => email.trim().toLowerCase()).filter(Boolean))
  const matches = new Map<string, unknown>()
  const ambiguous = new Set<string>()
  function add(email: string, row: unknown) {
    const key = email.trim().toLowerCase()
    if (!wanted.has(key)) return
    if (matches.has(key)) ambiguous.add(key)
    else matches.set(key, row)
  }
  if (json) {
    let rows: unknown
    try { rows = JSON.parse(source) } catch { throw new Error('请选择有效的 JSON 数组文件') }
    if (!Array.isArray(rows)) throw new Error('请选择有效的 JSON 数组文件')
    for (const row of rows) {
      if (typeof row?.email === 'string') add(row.email, row)
    }
  } else {
    for (const line of source.split(/\r\n?|\n/)) {
      if (!line.trim()) continue
      const fields = line.split(/----|[|\t,:\s]/)
      const email = fields.find(field => /^[^@\s]+@[^@\s]+$/.test(field))
      if (email) add(email, line)
    }
  }
  const output = Array.from(wanted)
    .filter(key => matches.has(key) && !ambiguous.has(key))
    .map(key => matches.get(key))
  return {
    count: output.length,
    skipped: emails.length - output.length,
    text: json ? JSON.stringify(output, null, 2) : output.join('\n'),
    format: json ? 'json' : 'txt',
  }
}

export function downloadText(text: string, format: string, count: number) {
  const type = format === 'json' ? 'application/json' : 'text/plain'
  const url = URL.createObjectURL(new Blob([text], { type: type + ';charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `账号资料-${count}条-${Date.now()}.${format}`
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
