import assert from 'node:assert/strict'
import { test } from 'node:test'
import { keyActionAccount, platformAuthorizationMessage } from '../src/views/accounts/keyAuthorization.ts'

const pending = { email: 'test@example.invalid', profile_id: 'original', access_token: 'old' }
const authorized = {
  ...pending, access_token: 'current',
  openai_api_key: { has_platform_credentials: true, platform_error: 'old error' },
}
const noReload = () => assert.fail('unnecessary list reload')

test('an authorized protocol login immediately reuses the account', async () => {
  assert.equal(await keyActionAccount(authorized, noReload), authorized)
})

test('late Platform authorization uses the updated token of the same profile', async () => {
  const rows = [{ ...authorized, profile_id: 'other' }, authorized]
  assert.equal(await keyActionAccount(pending, async () => rows), authorized)
})

test('do not substitute a different profile, even with the same email', async () => {
  await assert.rejects(keyActionAccount(pending, async () => [{ ...authorized, profile_id: 'other' }]), /记录已变化/)
  await assert.rejects(keyActionAccount(pending, async () => [{ ...authorized, email: 'new@example.invalid' }]), /记录已变化/)
  await assert.rejects(keyActionAccount(pending, async () => []), /记录已变化/)
})

test('failed login cannot be used for a Key action', async () => {
  await assert.rejects(keyActionAccount({ ...authorized, login_failed: true }, noReload), /登录失败/)
})

test('missing Platform authorization supplies a safe reason without a login prompt', async () => {
  const row = { ...pending, openai_api_key: { platform_error: 'Platform 授权要求账号密码，但本次登录没有可用密码' } }
  await assert.rejects(keyActionAccount(row, async () => [row]), /Platform 要求验证账号密码/)
  await assert.rejects(keyActionAccount(pending, async () => [pending]), /尚未获得 Platform 授权/)
  assert.doesNotMatch(platformAuthorizationMessage('callback https://example.invalid?code=secret'), /https|secret|无头/)
})
