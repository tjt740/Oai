import apiClient from './client'
import type { ExportProfile } from './accountData'
import type { ProxyGroup } from './proxy'

export type ClaimStatus = 'claimed' | 'unclaimed' | 'available' | 'unavailable'
export type AccountBackendStatus = '正常' | '限流' | '异常' | '禁用'
export type AccountStatusCategory = 'normal' | 'limited' | 'abnormal' | 'disabled'

export interface OpenAIAPIKeySummary {
  credit_benefit?: { status?: string; received?: boolean; amount_usd?: string; expires_at?: string; checked_at?: string; reason?: string } | null

  has_platform_credentials: boolean
  platform_connected_at?: string
  platform_error?: string
  has_key: boolean
  masked_key?: string
  api_key?: string
  key_name?: string
  created_at?: string
  key_expires_at?: string
  key_never_expires?: boolean
  auto_extract: boolean
  balance?: number | null
  total_granted?: number | null
  total_used?: number | null
  currency?: string
  credit_expires_at?: string
  organization_id?: string
  project_id?: string
  status?: string
  last_error?: string
  last_checked_at?: string
}

export interface RechargeTransaction {
  paid_at: string
  product: string
  plan: string
  amount_text: string
  status: string
}

export interface RechargeInfo {
  subscription_active?: boolean | null
  subscription_expires_at?: string | null
  subscription_error?: string
  latest_subscription: RechargeTransaction | null
  latest_credit: RechargeTransaction | null
  checked_at: string
}

export interface Account {
  id: string
  profile_id: string
  claim_status: ClaimStatus
  deferred_key?: boolean
  login_failed?: boolean
  claim_available_at?: number | null
  claimed_at?: string
  claimed_by?: string
  openai_api_key?: OpenAIAPIKeySummary
  recharge_info?: RechargeInfo
  access_token?: string
  backend_status?: string
  status_category?: AccountStatusCategory
  status_label?: string
  email?: string
  user_id?: string
  type?: string
  source_type?: string
  proxy?: string
  login_ip?: string
  login_socks5?: string
  login_ip_source?: string
  login_network_at?: string
  group_id?: string
  name: string
  status?: 'ready' | 'incomplete' | 'disabled' | 'invalid' | 'auto_disabled' | 'cooling' | 'backoff'
  status_reason?: string
  status_reason_code?:
    | 'disabled'
    | 'account_invalid'
    | ''
  cookie: string
  enabled: boolean
  auto_disabled?: boolean
  auto_disabled_reason?: string
  auto_disabled_at?: number
  health_fail_streak?: number
  last_health_check_at?: number
  failure_count: number
  success_count: number
  last_error: string
  last_error_kind?:
    | 'quota_exhausted'
    | 'parse_failure'
    | 'upstream_error'
    | 'auth_invalid'
    | ''
  last_used_at: number
  created_at: number
  updated_at: number
  is_demo?: boolean
}

export type EmailMatches = { matched: number; total: number; unmatched: string[] }

export interface AccountsResponse {
  claim_refresh_ms?: number | null
  batch?: EmailMatches | null
  accounts: Account[]
  total?: number
  all_total?: number
  page?: number
  page_size?: number
}

export interface AccountsBulkResponse {
  status: string
  success_count: number
  errors: string[]
}

export interface AccountGroup {
  id: string
  name: string
  proxy?: string
  proxy_group_id?: string
  enabled: boolean
  notes?: string
  account_count?: number
}

export interface AccountGroupPayload extends Partial<AccountGroup> {
  create_only?: boolean
}

export interface AccountRefreshProgress {
  total: number
  processed: number
  done: boolean
  error?: string | null
  status_counts?: Record<string, number>
  result?: {
    refreshed?: number
    errors?: Array<{ token?: string; error?: string } | string>
    items?: BackendAccount[]
  } | null
}

type BackendAccount = Record<string, any>

type BackendAccountsResponse = {
  claim_refresh_ms?: number | null
  batch?: EmailMatches | null
  items?: BackendAccount[]
  total?: number
  all_total?: number
  page?: number
  page_size?: number
}

type BackendAccountMutationResponse = {
  item?: BackendAccount
  items?: BackendAccount[]
  added?: number
  skipped?: number
  refreshed?: number
  updated?: number
  removed?: number
  errors?: Array<{ token?: string; error?: string } | string>
  group_id?: string
  groups?: AccountGroup[]
}

type OpenAIAPIKeyMutationResponse = {
  item?: OpenAIAPIKeySummary
  account?: BackendAccount
  created?: boolean
  api_key?: string
  warning?: string
}

type AccountImportPayload = Record<string, unknown>
type AccountImportOptions = {
  refresh?: boolean
  returnItems?: boolean
  duplicateMode?: 'skip' | 'overwrite'
}
type AccountImportCleanupResponse = {
  checked?: number
  abnormal?: number
  removed?: number
}

export const ACCOUNT_BACKEND_STATUS_VALUES = ['正常', '限流', '异常', '禁用'] as const
const ACCOUNT_STATUS_CATEGORY_VALUES = ['normal', 'limited', 'abnormal', 'disabled'] as const
const STATUS_NORMAL: AccountBackendStatus = '正常'
const STATUS_DISABLED: AccountBackendStatus = '禁用'
const STATUS_LIMITED: AccountBackendStatus = '限流'
const STATUS_INVALID: AccountBackendStatus = '异常'

const accountTokenById = new Map<string, string>()

function cleanString(value: unknown): string {
  return String(value || '').trim()
}

export function normalizeAccountBackendStatus(
  value: unknown,
  fallback: AccountBackendStatus = STATUS_NORMAL,
): AccountBackendStatus {
  const raw = cleanString(value)
  return ACCOUNT_BACKEND_STATUS_VALUES.includes(raw as AccountBackendStatus) ? raw as AccountBackendStatus : fallback
}

function toTimestampSeconds(value: unknown): number {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return Math.floor(value > 10_000_000_000 ? value / 1000 : value)
  }
  const raw = cleanString(value)
  if (!raw) return 0
  // The account store writes UTC timestamps even when it omits the offset.
  const iso = raw.replace(' ', 'T')
  const parsed = Date.parse(/T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(iso) ? iso + 'Z' : iso)
  return Number.isNaN(parsed) ? 0 : Math.floor(parsed / 1000)
}

function maskToken(token: string): string {
  if (!token) return ''
  if (token.length <= 12) return '********'
  return `${token.slice(0, 6)}...${token.slice(-4)}`
}

function isMaskedToken(value: string): boolean {
  return value.includes('...') || /^\*+$/.test(value)
}

function displayIdForAccount(item: BackendAccount, index: number, usedIds: Set<string>): string {
  const base = (
    cleanString(item.email)
    || cleanString(item.user_id)
    || cleanString(item.account_id)
    || `account-${index + 1}`
  ).slice(0, 96)
  let candidate = base
  let suffix = 2
  while (usedIds.has(candidate)) {
    candidate = `${base}#${suffix}`
    suffix += 1
  }
  usedIds.add(candidate)
  return candidate
}

function backendStatusToFrontend(item: BackendAccount): Pick<
  Account,
  'enabled' | 'status' | 'status_reason' | 'status_reason_code' | 'last_error_kind'
> {
  const rawStatus = cleanString(item.status)
  const lastRefreshError = cleanString(item.last_refresh_error || item.last_token_refresh_error)

  if (rawStatus === STATUS_DISABLED || rawStatus.toLowerCase() === 'disabled') {
    return {
      enabled: false,
      status: 'disabled',
      status_reason: '账号禁用',
      status_reason_code: 'disabled',
      last_error_kind: '',
    }
  }

  if (rawStatus === STATUS_INVALID || rawStatus.toLowerCase() === 'invalid') {
    return {
      enabled: true,
      status: 'invalid',
      status_reason: lastRefreshError || '账号鉴权异常',
      status_reason_code: 'account_invalid',
      last_error_kind: 'auth_invalid',
    }
  }

  const invalidCount = Number(item.invalid_count ?? 0) || 0
  if (invalidCount >= 1 && lastRefreshError && rawStatus !== STATUS_LIMITED) {
    return {
      enabled: true,
      status: 'invalid',
      status_reason: '已检测到鉴权异常，已进入统一异常处理流程。',
      status_reason_code: 'account_invalid',
      last_error_kind: 'auth_invalid',
    }
  }

  if (rawStatus === STATUS_LIMITED) {
    return {
      enabled: true,
      status: 'cooling',
      status_reason: '账号限流',
    }
  }

  return {
    enabled: true,
    status: 'ready',
    status_reason: lastRefreshError,
    status_reason_code: '',
    last_error_kind: lastRefreshError ? 'upstream_error' : '',
  }
}

function normalizeAccountStatusCategory(value: unknown): AccountStatusCategory | undefined {
  const raw = cleanString(value)
  return ACCOUNT_STATUS_CATEGORY_VALUES.includes(raw as AccountStatusCategory)
    ? raw as AccountStatusCategory
    : undefined
}

function mapBackendAccount(item: BackendAccount, index: number, usedIds: Set<string>): Account {
  const accessToken = cleanString(item.access_token || item.accessToken)
  const id = displayIdForAccount(item, index, usedIds)
  if (accessToken) accountTokenById.set(id, accessToken)

  const rawStatus = cleanString(item.status)
  const status = backendStatusToFrontend(item)
  const createdAt = toTimestampSeconds(item.created_at)
  const updatedAt = toTimestampSeconds(item.updated_at || item.last_used_at || item.created_at)
  const lastRefreshError = cleanString(item.last_refresh_error || item.last_token_refresh_error)
  const type = cleanString(item.type || item.plan_type || 'free')
  const sourceType = cleanString(item.source_type || 'web')
  const email = cleanString(item.email)
  const userId = cleanString(item.user_id)

  return {
    id,
    profile_id: cleanString(item.profile_id),
    claim_status: item.claim_status ?? 'unclaimed',
    deferred_key: Boolean(item.deferred_key),
    login_failed: Boolean(item.login_failed),
    claim_available_at: item.claim_available_at,
    claimed_at: cleanString(item.claimed_at),
    claimed_by: cleanString(item.claimed_by),
    openai_api_key: item.openai_api_key && typeof item.openai_api_key === 'object'
      ? item.openai_api_key as OpenAIAPIKeySummary
      : undefined,
    recharge_info: item.recharge_info && typeof item.recharge_info === 'object'
      ? item.recharge_info as RechargeInfo
      : undefined,
    access_token: accessToken,
    backend_status: rawStatus || STATUS_NORMAL,
    status_category: normalizeAccountStatusCategory(item.status_category),
    status_label: cleanString(item.status_label),
    email,
    user_id: userId,
    type,
    source_type: sourceType,
    proxy: cleanString(item.proxy),
    login_ip: cleanString(item.login_ip),
    login_socks5: cleanString(item.login_socks5),
    login_ip_source: cleanString(item.login_ip_source),
    login_network_at: cleanString(item.login_network_at),
    group_id: cleanString(item.group_id),
    name: email || `${type} / ${sourceType}`,
    cookie: maskToken(accessToken),
    enabled: status.enabled,
    status: status.status,
    status_reason: status.status_reason,
    status_reason_code: status.status_reason_code,
    failure_count: Number(item.fail ?? 0) || 0,
    success_count: Number(item.success ?? 0) || 0,
    last_error: lastRefreshError,
    last_error_kind: status.last_error_kind,
    last_used_at: toTimestampSeconds(item.last_used_at),
    created_at: createdAt,
    updated_at: updatedAt || createdAt,
  }
}

export type AccountSortField =
  | 'api_quota' | 'api_balance' | 'api_used'
  | 'created_at' | 'recharge_time' | 'claim_available_at' | 'claim_countdown'
  | 'last_checked_at' | 'credit_expiry' | 'key_expiry'

export type AccountSort = { sort_by: AccountSortField; sort_order: 'asc' | 'desc' }

export type DirectoryFilters = {
  emails?: string[]
  created_from?: number
  created_until?: number
}

export type AccountListParams = Partial<AccountSort> & DirectoryFilters & {
  api_missing?: 'key' | 'balance' | 'total_granted' | 'total_used'
  page?: number
  page_size?: number
  keyword?: string
  claim_status?: ClaimStatus | 'all'
  status?: 'all' | 'normal' | 'limited' | 'abnormal' | 'disabled'
  group_id?: string
}

function mapAccountsResponse(response: BackendAccountsResponse): AccountsResponse {
  accountTokenById.clear()
  const usedIds = new Set<string>()
  const accounts = (response.items || []).map((item, index) => mapBackendAccount(item, index, usedIds))
  return {
    accounts,
    claim_refresh_ms: response.claim_refresh_ms,
    batch: response.batch,
    total: Number.isFinite(Number(response.total)) ? Number(response.total) : accounts.length,
    all_total: Number.isFinite(Number(response.all_total)) ? Number(response.all_total) : undefined,
    page: Number.isFinite(Number(response.page)) ? Number(response.page) : undefined,
    page_size: Number.isFinite(Number(response.page_size)) ? Number(response.page_size) : undefined,
  }
}

function keyActionToken(account: Account) {
  if (account.login_failed || !account.access_token) throw new Error('没有可用的登录记录，请检查账号状态。')
  return account.access_token
}

function resolveToken(accountIdOrToken: string): string {
  const value = cleanString(accountIdOrToken)
  return accountTokenById.get(value) || value
}

function payloadToken(payload: Partial<Account>): string {
  const mappedToken = payload.id ? accountTokenById.get(payload.id) : ''
  const candidate = cleanString(payload.access_token || payload.cookie || mappedToken)
  if (candidate && !isMaskedToken(candidate)) return candidate
  return mappedToken || ''
}

function backendStatusForEnabled(enabled: boolean | undefined): AccountBackendStatus {
  return enabled === false ? STATUS_DISABLED : STATUS_NORMAL
}

function backendStatusForPayload(payload: Partial<Account>): AccountBackendStatus {
  const raw = cleanString(payload.backend_status || payload.status)
  if (ACCOUNT_BACKEND_STATUS_VALUES.includes(raw as AccountBackendStatus)) {
    return raw as AccountBackendStatus
  }
  return backendStatusForEnabled(payload.enabled)
}

function accountFromPayload(payload: Partial<Account>) {
  const accessToken = payloadToken(payload)
  if (!accessToken) {
    throw new Error('请填写 access token')
  }
  return {
    access_token: accessToken,
    type: payload.type,
    source_type: payload.source_type,
    proxy: payload.proxy,
    login_ip: payload.login_ip,
    login_socks5: payload.login_socks5,
    group_id: payload.group_id,
    status: backendStatusForPayload(payload),
  }
}

async function refreshAndPoll(accessTokens: string[]) {
  const start = await apiClient.post<{ access_tokens: string[] }, { progress_id: string }>(
    '/api/accounts/refresh',
    { access_tokens: accessTokens },
  )
  const progressId = cleanString(start.progress_id)
  if (!progressId) return { status: 'ok' }

  const deadline = Date.now() + 60_000
  while (Date.now() < deadline) {
    const progress = await apiClient.get<never, AccountRefreshProgress>(
      `/api/accounts/refresh/progress/${encodeURIComponent(progressId)}`,
    )
    const legacyProgress = progress as AccountRefreshProgress & { status?: string; finished?: boolean }
    if (progress.done || legacyProgress.status === 'done' || legacyProgress.finished) {
      if (progress.error) throw new Error(String(progress.error))
      const errors = Array.isArray(progress?.result?.errors) ? progress.result.errors : []
      if (errors.length) {
        const first = errors[0]
        const message = typeof first === 'string'
          ? first
          : [first?.token, first?.error].map(cleanString).filter(Boolean).join(': ')
        throw new Error(message || `账号刷新失败，共 ${errors.length} 个错误`)
      }
      return { status: 'ok', progress }
    }
    await new Promise((resolve) => window.setTimeout(resolve, 800))
  }
  throw new Error('刷新进度超时，请稍后重新打开列表查看结果')
}

async function refreshAndPollWithProgress(
  accountIdsOrTokens: string[],
  onProgress?: (progress: AccountRefreshProgress) => void,
  options?: { all?: boolean },
) {
  const accessTokens = Array.from(new Set(accountIdsOrTokens.map(resolveToken).filter(Boolean)))
  if (!accessTokens.length && !options?.all) {
    throw new Error('没有可刷新的 access token')
  }

  const start = await apiClient.post<{ access_tokens: string[] }, { progress_id: string }>(
    '/api/accounts/refresh',
    { access_tokens: accessTokens },
  )
  const progressId = cleanString(start.progress_id)
  if (!progressId) {
    return { status: 'ok', progress: null as AccountRefreshProgress | null }
  }

  const deadline = Date.now() + (
    options?.all ? 12 * 60 * 60 * 1000 : Math.max(90_000, accessTokens.length * 15_000)
  )
  while (Date.now() < deadline) {
    const progress = await apiClient.get<never, AccountRefreshProgress>(
      `/api/accounts/refresh/progress/${encodeURIComponent(progressId)}`,
    )
    onProgress?.(progress)
    if (progress.done || progress.error) {
      if (progress.error) throw new Error(String(progress.error))
      return { status: 'ok', progress }
    }
    await new Promise((resolve) => window.setTimeout(resolve, 900))
  }

  throw new Error('刷新进度超时，请稍后重新打开列表查看结果')
}

async function updateStatus(accountId: string, status: string) {
  const accessToken = resolveToken(accountId)
  const response = await apiClient.post<
    { access_token: string; status: string },
    BackendAccountMutationResponse
  >('/api/accounts/update', { access_token: accessToken, status })
  return {
    status: 'ok',
    account: response.item ? mapBackendAccount(response.item, 0, new Set()) : undefined,
  }
}

async function updateStatusBatch(accountIdsOrTokens: string[], status: string) {
  const accessTokens = Array.from(new Set(accountIdsOrTokens.map(resolveToken).filter(Boolean)))
  if (!accessTokens.length) {
    return { status: 'ok', success_count: 0, errors: [] as string[] }
  }
  const response = await apiClient.post<
    { access_tokens: string[]; status: string },
    BackendAccountMutationResponse
  >('/api/accounts/batch-update', { access_tokens: accessTokens, status })
  return {
    status: 'ok',
    success_count: Number(response.updated || 0),
    errors: Array.isArray(response.errors)
      ? response.errors.map((item) => (typeof item === 'string' ? item : String(item.error || item.token || ''))).filter(Boolean)
      : [],
  }
}

async function deleteAccountsByIds(accountIdsOrTokens: string[]) {
  const accessTokens = Array.from(new Set(accountIdsOrTokens.map(resolveToken).filter(Boolean)))
  if (!accessTokens.length) {
    return { status: 'ok', success_count: 0, errors: [] as string[] }
  }
  const response = await apiClient.request<unknown, BackendAccountMutationResponse>({
    method: 'DELETE',
    url: '/api/accounts',
    data: { tokens: accessTokens },
  })
  for (const accountId of accountIdsOrTokens) accountTokenById.delete(accountId)
  return {
    status: 'ok',
    success_count: Number(response.removed || 0),
    errors: Array.isArray(response.errors)
      ? response.errors.map((item) => (typeof item === 'string' ? item : String(item.error || item.token || ''))).filter(Boolean)
      : [],
  }
}

export type AccountKeyLabel = {
  api_key?: string
  email?: string
  masked_key?: string
  balance?: number | null
  currency?: string
}
type AccountRowSummary = Pick<Account, 'login_ip' | 'login_socks5'> & {
  openai_api_key: OpenAIAPIKeySummary
  refresh_error?: string
}

export const accountsApi = {
  rowSummary: (item: Account) => apiClient.post<Pick<Account, 'email' | 'user_id' | 'access_token'>, AccountRowSummary>(
    '/api/accounts/refresh-key', { email: item.email, user_id: item.user_id, access_token: accountTokenById.get(item.id) }, { timeout: 150000 },
  ),
  keyLabels: (params: AccountListParams) =>
    apiClient.post<never, { items: AccountKeyLabel[] }>('/api/accounts/key-export', params),

  setClaimed: (profile_ids: string[], claimed: boolean) =>
    apiClient.post<never, { updated: number }>('/api/accounts/claim-status', { profile_ids, claimed }),

  exportProfiles: (params: AccountListParams, selected: string[] | null) =>
    apiClient.post<never, { items: ExportProfile[] }>('/api/accounts/profile-export', {
      ...params,
      ...(selected === null ? { scope: 'filtered' } : { scope: 'selected', profile_ids: selected }),
    }),

  list: async (params?: AccountListParams) => {
    const response = params?.emails || params?.created_from != null || params?.created_until != null
      ? await apiClient.post<never, BackendAccountsResponse>('/api/accounts/search', params)
      : await apiClient.get<never, BackendAccountsResponse>('/api/accounts', { params })
    return mapAccountsResponse(response)
  },

  listGroups: () =>
    apiClient.get<never, { groups: AccountGroup[]; proxy_groups?: ProxyGroup[] }>('/api/account-groups'),

  saveGroup: (payload: AccountGroupPayload) =>
    apiClient.post<AccountGroupPayload, { group: AccountGroup; groups: AccountGroup[]; proxy_groups?: ProxyGroup[] }>(
      '/api/account-groups',
      payload,
    ),

  deleteGroup: (id: string) =>
    apiClient.delete<never, { deleted: string; groups: AccountGroup[]; proxy_groups?: ProxyGroup[]; items?: BackendAccount[] }>(
      `/api/account-groups/${encodeURIComponent(id)}`,
    ),

  upsert: async (payload: Partial<Account>) => {
    const account = accountFromPayload(payload)
    const existingToken = payload.id ? accountTokenById.get(payload.id) : ''
    if (existingToken && existingToken === account.access_token) {
      const response = await apiClient.post<
        {
          access_token: string
          type?: string
          source_type?: string
          status?: string
          proxy?: string
          login_ip?: string
          login_socks5?: string
          group_id?: string
        },
        BackendAccountMutationResponse
      >('/api/accounts/update', {
        access_token: existingToken,
        type: account.type,
        source_type: account.source_type,
        status: account.status,
        proxy: account.proxy,
        login_ip: account.login_ip,
        login_socks5: account.login_socks5,
        group_id: account.group_id,
      })
      return {
        status: 'ok',
        account: response.item ? mapBackendAccount(response.item, 0, new Set()) : undefined,
      }
    }

    const response = await apiClient.post<
      { tokens: string[]; accounts: Array<Record<string, unknown>> },
      { items?: BackendAccount[] }
    >('/api/accounts', {
      tokens: [],
      accounts: [account],
    })
    const mapped = mapAccountsResponse({ items: response.items || [] })
    return { status: 'ok', account: mapped.accounts.find((item) => item.access_token === account.access_token) || mapped.accounts[0] }
  },

  importAccounts: async (
    accountPayloads: AccountImportPayload[],
    fallbackSourceType = 'manual',
    options: AccountImportOptions = {},
  ) => {
    const deduped = new Map<string, AccountImportPayload>()
    for (const payload of accountPayloads) {
      if (!payload || typeof payload !== 'object') continue
      const accessToken = cleanString(payload.access_token || payload.accessToken || payload.cookie)
      if (!accessToken) continue
      const nextPayload: AccountImportPayload = {
        ...payload,
        access_token: accessToken,
        source_type: cleanString(payload.source_type) || fallbackSourceType,
        status: cleanString(payload.status) || STATUS_NORMAL,
      }
      // Keep the recorded login endpoint independent of later routing changes.
      if (nextPayload.source_type === 'batch-login' && !nextPayload.login_socks5) {
        const proxy = cleanString(payload.proxy)
        if (/^socks5h?:\/\//i.test(proxy)) {
          try {
            const endpoint = new URL(proxy)
            if (endpoint.hostname && endpoint.port) nextPayload.login_socks5 = endpoint.host
          } catch {
            // No usable endpoint was reported for the login.
          }
        }
      }
      delete nextPayload.accessToken
      deduped.set(accessToken, nextPayload)
    }
    const accounts = Array.from(deduped.values())
    if (!accounts.length) {
      return { status: 'ok', added: 0, skipped: 0, refreshed: 0, errors: [] as string[] }
    }
    const response = await apiClient.post<
      {
        tokens: string[]
        accounts: Array<Record<string, unknown>>
        refresh?: boolean
        return_items?: boolean
        duplicate_mode?: 'skip' | 'overwrite'
      },
      BackendAccountMutationResponse
    >('/api/accounts', {
      tokens: [],
      accounts,
      refresh: options.refresh ?? true,
      return_items: options.returnItems ?? false,
      duplicate_mode: options.duplicateMode ?? 'overwrite',
    })
    return {
      status: 'ok',
      added: Number(response.added || 0),
      skipped: Number(response.skipped || 0),
      refreshed: Number(response.refreshed || 0),
      errors: Array.isArray(response.errors)
        ? response.errors.map((item) => (typeof item === 'string' ? item : [item.token, item.error].filter(Boolean).join(': '))).filter(Boolean)
        : [],
    }
  },

  importTokens: async (tokens: string[], sourceType: string) => {
    const accounts = Array.from(new Set(tokens.map((token) => cleanString(token)).filter(Boolean)))
      .map((accessToken) => ({
        access_token: accessToken,
        type: 'free',
        source_type: sourceType,
        status: STATUS_NORMAL,
      }))
    return accountsApi.importAccounts(accounts, sourceType)
  },

  cleanupImportedAbnormalAccounts: async (tokens: string[], remove = false) => {
    const accessTokens = Array.from(new Set(tokens.map((token) => cleanString(token)).filter(Boolean)))
    if (!accessTokens.length) {
      return { status: 'ok', checked: 0, abnormal: 0, removed: 0 }
    }
    const response = await apiClient.post<
      { access_tokens: string[]; remove: boolean },
      AccountImportCleanupResponse
    >('/api/accounts/import-cleanup', {
      access_tokens: accessTokens,
      remove,
    })
    return {
      status: 'ok',
      checked: Number(response.checked || 0),
      abnormal: Number(response.abnormal || 0),
      removed: Number(response.removed || 0),
    }
  },

  delete: async (accountId: string) => {
    await deleteAccountsByIds([accountId])
    accountTokenById.delete(accountId)
    return { status: 'ok', deleted: accountId }
  },

  refreshToken: async (accountId: string) => {
    await refreshAndPoll([resolveToken(accountId)])
    return { status: 'ok', account: undefined as unknown as Account }
  },

  refreshAccountsWithProgress: (
    accountIdsOrTokens: string[],
    onProgress?: (progress: AccountRefreshProgress) => void,
  ) => refreshAndPollWithProgress(accountIdsOrTokens, onProgress),

  refreshAllAccountsWithProgress: (
    onProgress?: (progress: AccountRefreshProgress) => void,
  ) => refreshAndPollWithProgress([], onProgress, { all: true }),

  queryRechargeInfo: (accountId: string) =>
    apiClient.post<{ access_token: string }, RechargeInfo>('/api/accounts/recharge-info', {
      access_token: resolveToken(accountId),
    }),

  extractOpenAIAPIKey: async (account: Account) => {
    const response = await apiClient.post<{ access_token: string }, OpenAIAPIKeyMutationResponse>(
      '/api/accounts/openai-api-key/extract', { access_token: keyActionToken(account) }, { timeout: 0 },
    )
    return {
      item: response.item,
      account: response.account ? mapBackendAccount(response.account, 0, new Set()) : undefined,
      created: Boolean(response.created),
      apiKey: cleanString(response.api_key),
      warning: cleanString(response.warning),
    }
  },

  setOpenAIAPIKeyAuto: async (account: Account, enabled: boolean) => {
    const response = await apiClient.post<{ access_token: string; enabled: boolean }, OpenAIAPIKeyMutationResponse>(
      '/api/accounts/openai-api-key/auto', { access_token: keyActionToken(account), enabled }, { timeout: 120000 },
    )
    return {
      item: response.item,
      account: response.account ? mapBackendAccount(response.account, 0, new Set()) : undefined,
    }
  },

  bindGroup: async (accountIdsOrTokens: string[], groupId: string) => {
    const accessTokens = Array.from(new Set(accountIdsOrTokens.map(resolveToken).filter(Boolean)))
    const response = await apiClient.post<
      { access_tokens: string[]; group_id: string },
      BackendAccountMutationResponse
    >('/api/accounts/group', {
      access_tokens: accessTokens,
      group_id: groupId,
    })
    return {
      status: 'ok',
      updated: response.updated || 0,
      group_id: response.group_id || groupId,
      groups: response.groups || [],
      accounts: response.items ? mapAccountsResponse({ items: response.items }).accounts : [],
    }
  },

  enable: async (accountId: string) =>
    updateStatus(accountId, STATUS_NORMAL),

  disable: async (accountId: string) =>
    updateStatus(accountId, STATUS_DISABLED),

  bulkEnable: (accountIds: string[]) =>
    updateStatusBatch(accountIds, STATUS_NORMAL),

  bulkDisable: (accountIds: string[]) =>
    updateStatusBatch(accountIds, STATUS_DISABLED),

  bulkDelete: (accountIds: string[]) =>
    deleteAccountsByIds(accountIds),

}
