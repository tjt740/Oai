import type { ExportProfile, ProfileQuery, ProfileRow } from '@/api/accountData'

export const statusOptions = [
  { label: '全部状态', value: 'all' },
  { label: '正常', value: 'normal' },
  { label: '限流', value: 'limited' },
  { label: '异常', value: 'abnormal' },
  { label: '禁用', value: 'disabled' },
] as const

export const copyOptions = [
  { label: '账号资料', value: 'profile', hint: '邮箱----账号 ID----用户 ID----套餐' },
  { label: '仅邮箱', value: 'email', hint: '每个账号一行' },
  { label: '认证资料（脱敏）', value: 'auth', hint: '邮箱----密码（脱敏）----client_id----refresh_token（脱敏）' },
]

export function initialQuery(): ProfileQuery {
  return { search: '', owner: null, group_id: null, status: null, auth_type: '', start_date: null, end_date: null }
}

export function isBatch(search: string) {
  return search.includes('@') && search.split(/[\s\\,，;；、]+/).filter(Boolean).length > 1
}

const authLabels: Record<string, string> = {
  oauth: 'OAuth', graph: 'Graph API', password: '密码登录', 'batch-login': '协议登录',
  web: '网页登录', token: 'Token',
}

export function authLabel(key: string) {
  return authLabels[key] || key
}

export function groupLabel(row: ProfileRow) {
  return row.group_path.map(group => group.name).join(' / ') || '未分组'
}

export function displayName(row: ProfileRow) {
  return row.email || row.username || row.user_id || row.account_id || '未记录邮箱'
}

export function profileLine(row: ExportProfile, format: 'profile'): string
export function profileLine(row: ProfileRow, format: string): string
export function profileLine(row: ExportProfile | ProfileRow, format: string) {
  const fields = format === 'email' ? [row.email] : format === 'auth' && 'has_password' in row
    ? [row.email, row.has_password ? '••••••••' : '', row.client_id, row.has_refresh_token ? '••••••••' : '']
    : [row.email, row.account_id, row.user_id, row.type]
  return fields.map(field => field.replace(/[\r\n\t]/g, '')).join('----')
}

export async function writeClipboard(value: string) {
  try {
    await navigator.clipboard.writeText(value)
  } catch {
    const input = document.createElement('textarea')
    const previous = document.activeElement as HTMLElement | null
    input.value = value
    input.readOnly = true
    input.style.cssText = 'position:fixed;left:-9999px;top:0'
    document.body.append(input)
    try {
      input.select()
      if (!document.execCommand('copy')) throw new Error('复制失败，请检查剪贴板权限')
    } finally {
      input.remove()
      previous?.focus({ preventScroll: true })
    }
  }
}
