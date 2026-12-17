import assert from 'node:assert/strict'
import { test } from 'node:test'
import { claimCountdown } from '../src/views/accounts/claimCountdown.ts'

const now = Date.UTC(2026, 11, 18, 7, 15, 43, 130)
const minute = 60_000

test('fixed day-hour-minute text keeps the day field and crosses midnight correctly', () => {
  assert.deepEqual(claimCountdown(now + (1440 + 123) * minute, now), { text: '01天-02时-03分', next: now + minute })
  assert.equal(claimCountdown(now + 1440 * minute, now).text, '01天-00时-00分')
  assert.equal(claimCountdown(now + 1439 * minute, now).text, '00天-23时-59分')
  assert.equal(claimCountdown(now + 60 * minute, now).text, '00天-01时-00分')
})

test('refresh is relative to this deadline and the last partial minute stays pending', () => {
  const end = now + minute + 4000
  assert.deepEqual(claimCountdown(end, now), { text: '00天-00时-02分', next: now + 4000 })
  assert.deepEqual(claimCountdown(end, now + 4000), { text: '00天-00时-01分', next: end })
  assert.equal(claimCountdown(end, end - 1).text, '00天-00时-01分')
  assert.deepEqual(claimCountdown(end, end), { text: '已到可领时间', next: Infinity })
  assert.deepEqual(claimCountdown(end, end + minute), { text: '已到可领时间', next: Infinity })
})

test('no timer for unknown dates and no drift after a suspended tab resumes', () => {
  for (const missing of [null, NaN, Infinity]) {
    assert.deepEqual(claimCountdown(missing, now), { text: '未核验', next: Infinity })
  }
  const end = now + 1441 * minute
  assert.deepEqual(claimCountdown(end, now + 1440 * minute + 999), { text: '00天-00时-01分', next: end })
})
