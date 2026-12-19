import assert from 'node:assert/strict'
import { test } from 'node:test'
import { balanceAction, balanceNotice, hasBalance } from '../src/views/accounts/balanceAction.ts'

const row = (fields = {}) => ({
  profile_id: 'example',
  openai_api_key: { has_platform_credentials: true, has_key: false, ...fields },
})

test('the first balance check needs Platform authorization but no Key or seven-day wait', () => {
  assert.equal(balanceAction({ ...row(), claim_status: 'unavailable' }, false), 'query')
  assert.equal(balanceAction(row({ balance: null }), true), 'checking')
  assert.equal(balanceAction(row({ last_error: '连接超时' }), false), 'retry')
  assert.equal(balanceAction(row({ last_error: '创建 API Key 失败：不可用' }), false), 'query')
  assert.equal(balanceAction(row({ has_platform_credentials: false, last_error: '未授权' }), false), 'locked')
  assert.equal(balanceAction({ ...row(), login_failed: true }, false), 'locked')
})

test('valid amounts including zero and negative values survive errors', () => {
  for (const balance of [0, -1, 1.23]) {
    const item = row({ balance, last_error: '刷新失败' })
    assert.equal(hasBalance(item), true)
    assert.equal(balanceAction(item, false), 'refresh')
  }
  for (const balance of [undefined, null, NaN, Infinity, '0']) assert.equal(hasBalance(row({ balance })), false)
})

const now = Date.parse('2026-12-19T22:00:00+08:00')
const deadline = Date.parse('2026-12-20T01:34:21+08:00') / 1000
const scheduled = {
  ...row({ auto_extract: true }), deferred_key: true, claim_available_at: deadline,
  recharge_info: {
    latest_subscription: { status: 'paid', paid_at: '2026-12-13T01:34:21+08:00' },
    subscription_active: true, subscription_expires_at: '2027-01-13T01:34:21+08:00',
  },
}
const notice = (item, at = now) => balanceNotice(item, balanceAction(item, false), at)

test('scheduled checks use the server deadline, including legacy balance-only accounts', () => {
  const expected = { title: '待自动查询', at: deadline, action: '先查' }
  assert.deepEqual(notice(scheduled), expected)
  assert.equal(notice({ ...row(), claim_available_at: deadline }).reason, '等待首次查询')
  assert.deepEqual(notice({ ...row(), deferred_key: false, claim_available_at: deadline }), expected)
  assert.equal(notice(scheduled, deadline * 1000).reason, '已到核验时间')
})

test('no promised date for unverified billing, disabled checks or an inactive subscription', () => {
  for (const [patch, reason] of [
    [{ backend_status: '禁用' }, '账号已禁用'],
    [row({ auto_extract: false }), '自动提取已关闭'],
    [{ claim_available_at: null }, '付款时间未核验'],
    [{ recharge_info: { subscription_active: false } }, '订阅已失效'],
    [{ recharge_info: { ...scheduled.recharge_info, subscription_expires_at: null } }, '有效期未核实'],
    [{ recharge_info: { ...scheduled.recharge_info, subscription_expires_at: '2026-12-19T23:00:00+08:00' } }, '订阅将提前到期'],
  ]) {
    const result = notice({ ...scheduled, ...patch })
    assert.equal(result.reason, reason)
    assert.equal(result.at, undefined)
  }
  assert.deepEqual(notice(row({ has_platform_credentials: false })), { title: '未授权', reason: '需 Platform 授权' })
  assert.equal(notice({ ...row(), login_failed: true }).title, '登录失败')
})

test('failure shows a manual retry with a safe reason', () => {
  const item = row({ last_error: 'timeout https://example.invalid/private' })
  assert.deepEqual(notice(item), { title: '查询失败', reason: '连接超时', action: '重试' })
  assert.equal(notice(row({ last_error: 'https://example.invalid/private' })).reason, '请查看详情')
  assert.deepEqual(notice(row({ last_error: 'HTTP 429' })), { title: '查询失败', reason: '上游限流', action: '重试' })
})
