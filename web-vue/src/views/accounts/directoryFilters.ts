import type { DirectoryFilters } from '@/api/accounts'

export function parseEmails(text: string) {
  const unique = new Map<string, string>()
  const invalid: number[] = []
  let duplicates = 0
  text.split(/\r\n?|\n/).forEach((line, index) => {
    for (const email of line.split(/[\s\\,，;；、]+/).filter(Boolean)) {
      if (email.length > 320 || !/^[^\s@]+@[^\s@]+$/.test(email)) {
        if (invalid.at(-1) !== index + 1) invalid.push(index + 1)
        continue
      }
      const key = email.toLowerCase()
      if (unique.has(key)) duplicates++
      else unique.set(key, email)
    }
  })
  const emails = Array.from(unique.values())
  const error = invalid.length
    ? `第 ${invalid.slice(0, 5).join('、')}${invalid.length > 5 ? ' 等' : ''} 行格式有误，请填写完整邮箱，用换行、空格或逗号分隔`
    : emails.length > 10000 ? '一次最多查询 10000 个不同邮箱' : ''
  return { emails, duplicates, error }
}

export function searchEmails(text: string): string[] | undefined {
  const parsed = parseEmails(text)
  return !parsed.error && parsed.emails.length + parsed.duplicates > 1 ? parsed.emails : undefined
}

// Use the same browser-local clock and minute precision as the creation column.
export function localMinute(seconds?: number) {
  if (seconds == null) return ''
  const date = new Date(seconds * 1000)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

export function timeRange(start: string, end: string): DirectoryFilters {
  const range: DirectoryFilters = {}
  if (start) range.created_from = Date.parse(start) / 1000
  if (end) range.created_until = Date.parse(end) / 1000 + 60
  return range
}

export function rangeLabel(filters: DirectoryFilters) {
  const from = localMinute(filters.created_from).replace('T', ' ')
  const to = filters.created_until == null ? '' : localMinute(filters.created_until - 60).replace('T', ' ')
  if (from && to) return from + ' 至 ' + (from.slice(0, 10) === to.slice(0, 10) ? to.slice(11) : to)
  return from ? '从 ' + from + ' 起' : to ? '截至 ' + to : ''
}
