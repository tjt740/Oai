import type { Account, AccountGroup } from '@/api/accounts'
import type { ProxyGroup } from '@/api/proxy'
import { parseProxyReference, proxyReferenceLabel } from '@/api/proxy'
import { proxyDisplayUrl } from '@/lib/proxyDisplay'
import { PILL_TONE_CLASS } from '@/lib/pillTones'

export type AccountStatusFilter = 'all' | 'normal' | 'limited' | 'abnormal' | 'disabled'

export type AccountGroupRow = AccountGroup & {
  raw: AccountGroup
  account_count: number
  proxy_label: string
}

export type AccountProgressMetricItem = {
  key: string
  label: string
  value: string | number
}

const ACCOUNT_STATUS_CATEGORY_VALUES = ['normal', 'limited', 'abnormal', 'disabled'] as const
const ACCOUNT_STATUS_LABELS: Record<Exclude<AccountStatusFilter, 'all'>, string> = {
  normal: '正常',
  limited: '限流',
  abnormal: '异常',
  disabled: '禁用',
}

function cleanString(value: unknown): string {
  return String(value || '').trim()
}

function accountStatusCategoryValue(item: Account): Exclude<AccountStatusFilter, 'all'> | '' {
  const raw = cleanString(item.status_category)
  return ACCOUNT_STATUS_CATEGORY_VALUES.includes(raw as Exclude<AccountStatusFilter, 'all'>)
    ? raw as Exclude<AccountStatusFilter, 'all'>
    : ''
}

function formatDateTime(timestampSeconds: number): string {
  const date = new Date(timestampSeconds * 1000)
  if (Number.isNaN(date.getTime())) return '-'
  const yyyy = date.getFullYear()
  const mm = String(date.getMonth() + 1).padStart(2, '0')
  const dd = String(date.getDate()).padStart(2, '0')
  const hh = String(date.getHours()).padStart(2, '0')
  const mi = String(date.getMinutes()).padStart(2, '0')
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}`
}

export function formatAccountDate(timestampSeconds?: number): string {
  const value = Number(timestampSeconds || 0)
  if (!Number.isFinite(value) || value <= 0) return '-'
  return formatDateTime(value)
}

export function statusText(item: Account): string {
  const category = accountStatusCategoryValue(item)
  if (category) return ACCOUNT_STATUS_LABELS[category]

  const backendStatus = String(item.backend_status || '').trim()
  const status = String(item.status || '').trim().toLowerCase()
  const reasonCode = String(item.status_reason_code || '').toLowerCase()
  const errorKind = String(item.last_error_kind || '').toLowerCase()

  if (!item.enabled || status === 'disabled' || backendStatus === '禁用') return '禁用'
  if (
    backendStatus === '异常' ||
    status === 'abnormal' ||
    status === 'invalid' ||
    reasonCode === 'account_invalid' ||
    reasonCode === 'parse_failure' ||
    reasonCode === 'upstream_error' ||
    errorKind === 'auth_invalid' ||
    errorKind === 'parse_failure' ||
    errorKind === 'upstream_error'
  ) return '异常'
  if (
    backendStatus === '限流' ||
    status === 'limited' ||
    status === 'rate_limited' ||
    status === 'cooling' ||
    errorKind === 'quota_exhausted'
  ) return '限流'
  return '正常'
}

export function statusCategory(item: Account): Exclude<AccountStatusFilter, 'all'> {
  const category = accountStatusCategoryValue(item)
  if (category) return category

  const text = statusText(item)
  if (text === '禁用') return 'disabled'
  if (text === '正常') return 'normal'
  if (text === '限流') return 'limited'
  return 'abnormal'
}

export function statusClass(item: Account): string {
  const category = statusCategory(item)
  if (category === 'normal') return PILL_TONE_CLASS.success
  if (category === 'limited') return PILL_TONE_CLASS.warning
  if (category === 'abnormal') return PILL_TONE_CLASS.danger
  if (category === 'disabled') return PILL_TONE_CLASS.neutral
  return PILL_TONE_CLASS.neutral
}

export function statusReason(item: Account): string {
  const explicitReason = String(item.status_reason || '').trim()
  if (explicitReason) return explicitReason

  if (String(item.last_error_kind || '').toLowerCase() === 'auth_invalid') {
    return '登录态失效'
  }

  const lastError = String(item.last_error || '').trim()
  if (lastError) return lastError
  if (!item.enabled || item.status === 'disabled') return '账号禁用'
  if (item.status === 'incomplete') return '配置不完整，请检查 access token、账号类型或代理'
  if (item.status === 'invalid') return '账号鉴权异常'
  return '账号正常可用'
}

export function statusRawError(item: Account): string {
  const raw = String(item.last_error || '').trim()
  if (!raw) return ''
  const human = String(item.status_reason || '').trim()
  return raw === human ? '' : raw
}

export function rowClass(item: Account): string {
  const category = statusCategory(item)
  if (category === 'disabled') return 'bg-muted/50'
  if (category === 'abnormal') return 'bg-rose-500/5'
  if (category === 'limited') return 'bg-amber-500/5'
  if (!item.access_token && !item.cookie) return 'bg-muted/30'
  return ''
}

export function accountPrimaryText(item: Account): string {
  return cleanString(item.email) || cleanString(item.user_id) || cleanString(item.name) || item.id
}

export function accountSecondaryText(item: Account): string {
  const userId = cleanString(item.user_id)
  const email = cleanString(item.email)
  if (email && userId) return userId
  return item.id
}

export function openAIAPIKeyText(item: Account): string {
  const summary = item.openai_api_key
  if (!summary?.has_key) return summary?.has_platform_credentials ? '未提取' : '未授权'
  return summary.api_key || summary.masked_key || '已提取'
}

export function openAIAPIKeyPreviewText(item: Account): string {
  const summary = item.openai_api_key
  if (!summary?.has_key) return summary?.has_platform_credentials ? '未提取' : '未授权'
  const masked = cleanString(summary.masked_key)
  if (masked && masked !== summary.api_key) return masked
  const key = cleanString(summary.api_key)
  return key.length > 8 ? `••••••${key.slice(-4)}` : '已提取'
}

export function openAIAPIKeyBalanceText(
  item: Account,
  field: 'balance' | 'total_granted' | 'total_used' = 'balance',
): string {
  const value = item.openai_api_key?.[field]
  if (typeof value !== 'number' || !Number.isFinite(value)) return '未读取'
  return `${item.openai_api_key?.currency || 'USD'} ${value.toFixed(2)}`
}

export function openAIAPIKeyExpiryText(item: Account): string {
  const summary = item.openai_api_key
  if (!summary?.has_key) return '-'
  if (summary.key_expires_at) {
    const timestamp = Date.parse(summary.key_expires_at)
    if (!Number.isNaN(timestamp)) return formatAccountDate(Math.floor(timestamp / 1000))
  }
  return summary.key_never_expires ? '永不过期' : '未提供'
}

export function openAIAPIKeyCreditExpiryText(item: Account): string {
  const value = cleanString(item.openai_api_key?.credit_expires_at)
  if (!value) return '-'
  const timestamp = Date.parse(value)
  return Number.isNaN(timestamp) ? value : formatAccountDate(Math.floor(timestamp / 1000))
}

const ACCOUNT_PLAN_LABELS: Record<string, string> = {
  go: 'Go',
  chatgptgo: 'Go',
  plus: 'Plus',
  chatgptplus: 'Plus',
  pro100: 'Pro 100',
  chatgptpro100: 'Pro 100',
  prolite: 'Pro 100',
  chatgptprolite: 'Pro 100',
  pro: 'Pro 200',
  pro200: 'Pro 200',
  chatgptpro: 'Pro 200',
  chatgptpro200: 'Pro 200',
  pro500: 'Pro 500',
  chatgptpro500: 'Pro 500',
  promax: 'Pro 500',
  chatgptpromax: 'Pro 500',
}

export function accountPlanKind(item: Account): string {
  const normalized = cleanString(item.type).toLowerCase().replace(/[\s_-]+/g, '')
  if (normalized in ACCOUNT_PLAN_LABELS) {
    if (['go', 'chatgptgo'].includes(normalized)) return 'go'
    if (['plus', 'chatgptplus'].includes(normalized)) return 'plus'
    if (['pro100', 'chatgptpro100', 'prolite', 'chatgptprolite'].includes(normalized)) return 'pro100'
    if (['pro', 'pro200', 'chatgptpro', 'chatgptpro200'].includes(normalized)) return 'pro200'
    return 'pro500'
  }
  return normalized || 'free'
}

export function accountTypeText(item: Account): string {
  const original = cleanString(item.type)
  return ACCOUNT_PLAN_LABELS[accountPlanKind(item)] || original || 'free'
}

export function accountSourceOnlyText(item: Account): string {
  return cleanString(item.source_type) || 'web'
}

export function accountSourceText(item: Account): string {
  return `${accountTypeText(item)} / ${accountSourceOnlyText(item)}`
}

export function accountProxyText(item: Account): string {
  return proxyReferenceLabel(item.proxy)
}

export function accountTokenPreview(item: Account): string {
  const masked = cleanString(item.cookie)
  if (masked) return masked
  const token = cleanString(item.access_token)
  if (!token) return '缺失'
  if (token.length <= 12) return '********'
  return `${token.slice(0, 6)}...${token.slice(-4)}`
}

export function accountCreatedText(item: Account): string {
  return formatAccountDate(item.created_at)
}

export function accountRechargeTimestamp(item: Account): number | null {
  const records = [item.recharge_info?.latest_subscription, item.recharge_info?.latest_credit]
  let latest: number | null = null
  for (const record of records) {
    const timestamp = Date.parse(record?.paid_at || '')
    if (!Number.isNaN(timestamp) && (latest === null || timestamp > latest)) latest = timestamp
  }
  return latest
}

export function accountClaimTimestamp(item: Account): number | null {
  if (item.claim_available_at !== undefined) {
    return item.claim_available_at === null ? null : item.claim_available_at * 1000
  }
  const recharge = accountRechargeTimestamp(item)
  return recharge === null ? null : recharge + 7 * 24 * 60 * 60 * 1000
}

export function accountRechargeTimeText(item: Account): string {
  const timestamp = accountRechargeTimestamp(item)
  return timestamp === null ? '未核验' : formatAccountDate(Math.floor(timestamp / 1000))
}

export function subscriptionValidityText(info: Account['recharge_info']): string {
  if (info?.subscription_error) return info.subscription_error
  if (info?.subscription_active === false) return '当前无有效付费订阅'
  const expiry = Date.parse(info?.subscription_expires_at || '')
  if (!info?.subscription_active || !Number.isFinite(expiry)) return '订阅有效期未核实'
  if (expiry <= Date.now()) return '订阅已到期'
  return '订阅有效至 ' + formatAccountDate(Math.floor(expiry / 1000))
}

export function accountClaimTimeText(item: Account): string {
  if (item.deferred_key && item.claim_available_at === null && item.recharge_info?.subscription_active === false) return '订阅已失效'
  const timestamp = accountClaimTimestamp(item)
  return timestamp === null ? '未核验' : formatAccountDate(Math.floor(timestamp / 1000))
}

export function accountStatusDetailText(
  item: Account,
  groupLabel: (groupId: string | undefined) => string,
  proxyText: (account: Account) => string = accountProxyText,
): string {
  return [
    statusReason(item),
    `账号组：${groupLabel(item.group_id)}`,
    `代理：${proxyText(item)}`,
  ].filter(Boolean).join('\n')
}

export function accountGroupNameMap(groups: readonly AccountGroup[]): Map<string, string> {
  return new Map(groups.map((group) => [group.id, group.name || group.id]))
}

export function accountGroupLabel(groupId: string | undefined, groupNames: ReadonlyMap<string, string>): string {
  const id = cleanString(groupId)
  if (!id) return '未分组'
  return groupNames.get(id) || id
}

export function accountGroupProxyLabel(group: AccountGroup, proxyGroups: readonly ProxyGroup[]): string {
  const legacyProxyGroupId = cleanString(group.proxy_group_id)
  const proxyReference = parseProxyReference(group.proxy || (legacyProxyGroupId ? `group:${legacyProxyGroupId}` : ''))
  const proxyGroup = proxyReference.mode === 'group'
    ? proxyGroups.find((item) => item.id === proxyReference.value)
    : null
  if (proxyReference.mode === 'global') return '使用默认出口'
  if (proxyReference.mode === 'direct') return '强制直连'
  if (proxyReference.mode === 'group') return `代理组：${proxyGroup?.name || proxyReference.value || '-'}`
  if (proxyReference.mode === 'profile') return `历史代理：${proxyReference.value || '-'}`
  return proxyDisplayUrl(proxyReference.value) || '自定义代理'
}

export function buildAccountGroupRows(
  groups: readonly AccountGroup[],
  proxyGroups: readonly ProxyGroup[],
): AccountGroupRow[] {
  return groups.map((group) => ({
    ...group,
    raw: group,
    name: group.name || group.id,
    account_count: Number(group.account_count || 0),
    proxy_label: accountGroupProxyLabel(group, proxyGroups),
  }))
}

export function buildAccountProgressMetricItems(
  metricLabel: string,
  metricValue: string | number,
  statusTextValue: string,
): AccountProgressMetricItem[] {
  return [
    {
      key: 'metric',
      label: metricLabel,
      value: metricValue,
    },
    {
      key: 'status',
      label: '状态',
      value: statusTextValue,
    },
  ]
}
