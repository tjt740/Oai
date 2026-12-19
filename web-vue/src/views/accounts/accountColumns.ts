export const ACCOUNT_COLUMN_DEFINITIONS = [
  { key: 'email', label: '账号', width: 230 },
  { key: 'status', label: '状态', width: 66 },
  { key: 'type', label: '套餐', width: 68 },
  { key: 'claim_status', label: '领取状态', width: 92 },
  { key: 'api_key', label: 'API Key', width: 172 },
  { key: 'api_balance', label: 'API 余额', width: 136 },
  { key: 'api_quota', label: 'API 总额度', width: 112 },
  { key: 'recharge_time', label: '充值时间（账单核验）', width: 178 },
  { key: 'claim_available_at', label: '预计可领时间', width: 142 },
  { key: 'claim_countdown', label: '剩余倒计时', width: 150 },
  { key: 'login_network', label: '登录 IP / 国家', width: 124 },
  { key: 'group', label: '账号组', width: 96 },
  { key: 'created_at', label: '创建时间', width: 142 },
  { key: 'token', label: 'Token', width: 154 },
  { key: 'key_expiry', label: 'Key 有效期', width: 148 },
  { key: 'credit_expiry', label: '余额有效期', width: 148 },
] as const

export type AccountColumnKey = typeof ACCOUNT_COLUMN_DEFINITIONS[number]['key']
export type AccountColumnDefinition = typeof ACCOUNT_COLUMN_DEFINITIONS[number]

export const DEFAULT_ACCOUNT_COLUMN_ORDER = ACCOUNT_COLUMN_DEFINITIONS.map(column => column.key)
export const API_COLUMNS = ['api_key', 'api_balance', 'api_quota'] as const
export const BILLING_COLUMNS = ['recharge_time', 'claim_available_at', 'claim_countdown'] as const
export type ApiColumnKey = typeof API_COLUMNS[number]
export function isApiColumn(key: AccountColumnKey): key is ApiColumnKey {
  return API_COLUMNS.some(field => field === key)
}
export const DEFAULT_VISIBLE_COLUMNS: AccountColumnKey[] = [
  'email', 'status', 'type', 'claim_status', ...API_COLUMNS, ...BILLING_COLUMNS, 'created_at',
]

export const ACCOUNT_COLUMN_MAP = Object.fromEntries(
  ACCOUNT_COLUMN_DEFINITIONS.map(column => [column.key, column]),
) as Record<AccountColumnKey, AccountColumnDefinition>

export function normalizeAccountColumnOrder(value: unknown): AccountColumnKey[] {
  const stored = Array.isArray(value) ? value : []
  // The previous page saved its default order even if the user never changed it.
  if (stored.join(',') === 'email,api_key,api_balance,token,type,source,status,key_expiry,credit_expiry,created_at,restore_at') {
    return [...DEFAULT_ACCOUNT_COLUMN_ORDER]
  }
  const validKeys = stored.filter((key): key is AccountColumnKey => (
    typeof key === 'string' && DEFAULT_ACCOUNT_COLUMN_ORDER.includes(key as AccountColumnKey)
  ))
  if (validKeys.length && !validKeys.includes('claim_status')) {
    const anchor = validKeys.includes('type') ? 'type' : 'status'
    validKeys.splice(validKeys.indexOf(anchor) + 1, 0, 'claim_status')
  }
  return [...new Set<AccountColumnKey>(['email', ...validKeys, ...DEFAULT_ACCOUNT_COLUMN_ORDER])]
}

export function accountVisibleColumns(layout: unknown, saved: unknown): AccountColumnKey[] {
  if (!Array.isArray(saved)) return [...DEFAULT_VISIBLE_COLUMNS]
  const visible = new Set(saved)
  const priorOrder = Array.isArray(layout) ? layout : []
  if (!priorOrder.includes('claim_status')) {
    const previousDefaults = ['email', 'status', 'type', ...API_COLUMNS, ...BILLING_COLUMNS, 'login_network', 'group', 'created_at']
    if (previousDefaults.length === visible.size && previousDefaults.every(key => visible.has(key))) {
      return [...DEFAULT_VISIBLE_COLUMNS]
    }
    visible.add('claim_status')
  }
  for (const key of BILLING_COLUMNS) {
    if (!priorOrder.includes(key)) visible.add(key)
  }
  return normalizeAccountColumnOrder(layout).filter(key => key === 'email' || visible.has(key))
}
