import type { Account } from '@/api/accounts'

// Login errors can contain callback URLs. Only show known, non-sensitive reasons.
export function platformAuthorizationMessage(error?: string): string {
  const reason = error || ''
  if (reason.includes('要求账号密码') || reason.includes('需要账号密码或邮箱验证码')) {
    return 'Platform 授权未完成。请重新提交该账号的原始登录资料，完成密码或邮箱验证码验证。'
  }
  if (reason.includes('要求身份验证器')) return 'Platform 需要身份验证器验证，本次授权未完成。'
  if (reason.includes('要求邮箱验证码')) return 'Platform 需要邮箱验证码，本次授权未完成。'
  if (reason.includes('密码验证失败')) return 'Platform 密码验证失败，请检查账号密码。'
  return '尚未获得 Platform 授权，暂时无法领取 Key。'
}

export async function keyActionAccount(item: Account, refresh: () => Promise<Account[]>): Promise<Account> {
  if (item.login_failed) throw new Error('账号登录失败，无法领取 Key。')
  if (item.openai_api_key?.has_platform_credentials) return item

  // A login may have finished since the list was loaded. Recheck local records
  // without requesting a new login or triggering a balance refresh.
  const rows = await refresh()
  const current = rows.find(row => item.profile_id
    ? row.profile_id === item.profile_id
    : item.access_token && row.access_token === item.access_token)
  if (!current || current.email !== item.email || current.login_failed) {
    throw new Error('账号记录已变化，请刷新账号列表后再试。')
  }
  if (!current.openai_api_key?.has_platform_credentials) {
    throw new Error(platformAuthorizationMessage(current.openai_api_key?.platform_error))
  }
  return current
}
