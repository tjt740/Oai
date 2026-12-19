import apiClient from './client'
import type { AccountStatusCategory } from './accounts'

export interface ProfileRow {
  id: string
  email: string
  username: string
  account_id: string
  user_id: string
  type: string
  created_by_admin: string
  created_at: string
  deleted_at: string
  status_category: AccountStatusCategory
  status_label: string
  group_path: { id: string; name: string }[]
  auth_type: string
  client_id: string
  has_password: boolean
  has_refresh_token: boolean
}

export type ExportProfile = Pick<ProfileRow, 'email' | 'account_id' | 'user_id' | 'type'>

export interface ProfileDetail extends ProfileRow {
  source_type: string
  updated_at: string
  last_used_at: string
  last_remote_checked_at: string
  restore_at: string
  login_ip: string
  login_socks5: string
}

export interface ProfileQuery {
  search: string
  status: AccountStatusCategory | 'all' | null
  owner: string | null
  group_id: string | null
  auth_type: string
  start_date: string | null
  end_date: string | null
}

export interface ProfilePage {
  items: ProfileRow[]
  page: number
  page_size: number
  total: number
  filters: {
    owners: string[]
    groups: { value: string; label: string }[]
    auth_types: string[]
  }
  batch: { matched: number; total: number; unmatched: string[] } | null
}

const url = '/api/account-data'

export const accountDataApi = {
  list: (filters: ProfileQuery, page: number, pageSize: number, signal: AbortSignal) =>
    apiClient.post<never, ProfilePage>(url, { ...filters, page, page_size: pageSize }, { signal }),
  detail: (id: string, signal: AbortSignal) =>
    apiClient.get<never, ProfileDetail>(`${url}/${encodeURIComponent(id)}`, { signal }),
  copy: (ids: string[], signal: AbortSignal) =>
    apiClient.post<never, { items: ProfileRow[] }>(`${url}/copy`, { ids }, { signal }),
}
