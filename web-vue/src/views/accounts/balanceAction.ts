import type { Account } from '@/api/accounts'

export function hasBalance(item: Account) {
  return Number.isFinite(item.openai_api_key?.balance)
}

export function balanceAction(item: Account, querying: boolean) {
  const summary = item.openai_api_key
  if (item.login_failed || !summary?.has_platform_credentials) return 'locked'
  if (querying) return 'checking'
  if (hasBalance(item)) return 'refresh'
  return summary.last_error && !summary.last_error.startsWith('创建 API Key 失败') ? 'retry' : 'query'
}

// Upstream errors may contain credentials or callback URLs. Show only known reasons in the table.
function failureReason(error = '') {
  if (/限流|过于频繁|429|rate.limit/i.test(error)) return '上游限流'
  if (/超时|timeout|timed out/i.test(error)) return '连接超时'
  if (/组织|项目/.test(error)) return '组织或项目不可用'
  if (/已失效|401|expired/i.test(error)) return '授权已失效'
  if (/403|permission/i.test(error)) return '访问受限'
  if (/连接|网络|network|connect/i.test(error)) return '连接失败'
  if (/有效金额|数据结构|无法识别/.test(error)) return '返回数据异常'
  return '请查看详情'
}

type BalanceNotice = { title: string; reason?: string; at?: number; action?: string }

export function balanceNotice(
  item: Account, mode: ReturnType<typeof balanceAction>, now = Date.now(),
): BalanceNotice {
  const summary = item.openai_api_key
  switch (mode) {
    case 'locked': return item.login_failed
      ? { title: '登录失败', reason: '请重新登录' }
      : { title: '未授权', reason: '需 Platform 授权' }
    case 'checking': return { title: '查询中' }
    case 'retry': return { title: '查询失败', reason: failureReason(summary?.last_error), action: '重试' }
    case 'refresh': return { title: '刷新余额' }
  }
  const manual = (reason: string) => ({ title: '尚未查询', reason, action: '查询' })
  if (item.backend_status === '禁用') return manual('账号已禁用')
  if (item.deferred_key === undefined) return manual('等待首次查询')
  const due = item.claim_available_at
  if (item.deferred_key) {
    if (!summary?.auto_extract) return manual('自动提取已关闭')
    const info = item.recharge_info
    const expiry = Date.parse(info?.subscription_expires_at || '')
    if (info?.subscription_active === false || expiry <= now) return manual('订阅已失效')
    if (!info?.latest_subscription) return manual('付款时间未核验')
    if (!info.subscription_active || !Number.isFinite(expiry)) return manual('有效期未核实')
    if (due && expiry <= due * 1000) return manual('订阅将提前到期')
  }
  if (!due || !Number.isFinite(due) || due <= 0) return manual('付款时间未核验')
  return due * 1000 > now
    ? { title: '待自动查询', at: due, action: '先查' }
    : { title: '待自动查询', reason: '已到核验时间', action: '先查' }
}
