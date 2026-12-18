import type { AccountSort, AccountSortField } from '@/api/accounts'
import { getJsonPreference, preferenceKeys } from '@/lib/preferences'
import { ACCOUNT_COLUMN_MAP } from './accountColumns'

const labels: Record<AccountSortField, string> = {
  api_quota: ACCOUNT_COLUMN_MAP.api_quota.label,
  api_balance: ACCOUNT_COLUMN_MAP.api_balance.label,
  api_used: '本月 API 用量',
  created_at: ACCOUNT_COLUMN_MAP.created_at.label,
  recharge_time: '充值时间',
  claim_available_at: ACCOUNT_COLUMN_MAP.claim_available_at.label,
  claim_countdown: ACCOUNT_COLUMN_MAP.claim_countdown.label,
  last_checked_at: '余额更新时间',
  credit_expiry: ACCOUNT_COLUMN_MAP.credit_expiry.label,
  key_expiry: ACCOUNT_COLUMN_MAP.key_expiry.label,
}

export const accountSortOptions = [
  { value: '', label: '默认排序' },
  ...Object.entries(labels).map(([value, label]) => ({ value, label })),
]

export function isSortField(value: unknown): value is AccountSortField {
  return typeof value === 'string' && Object.hasOwn(labels, value)
}

export function savedAccountSort(): AccountSort | null {
  const saved = getJsonPreference<AccountSort | null>(preferenceKeys.accountsSort, null)
  if (!saved || !isSortField(saved.sort_by) || !['asc', 'desc'].includes(saved.sort_order)) return null
  return { sort_by: saved.sort_by, sort_order: saved.sort_order }
}

export function initialSort(field: AccountSortField): AccountSort {
  const soonestFirst = ['claim_available_at', 'claim_countdown', 'credit_expiry', 'key_expiry'].includes(field)
  return { sort_by: field, sort_order: soonestFirst ? 'asc' : 'desc' }
}

export function reverseSort(sort: AccountSort): AccountSort {
  return { ...sort, sort_order: sort.sort_order === 'asc' ? 'desc' : 'asc' }
}

export function nextColumnSort(current: AccountSort | null, field: AccountSortField): AccountSort | null {
  const first = initialSort(field)
  if (current?.sort_by !== field) return first
  return current.sort_order === first.sort_order ? reverseSort(current) : null
}
