import assert from 'node:assert/strict'
import { test } from 'node:test'
import { groupLabel, initialQuery, isBatch, profileLine } from '../src/views/accounts/profileView.ts'

test('batch searches follow the mailbox delimiters and keep explicit status optional', () => {
  assert.equal(initialQuery().status, null)
  assert.equal(isBatch('user@example.org;'), false)
  assert.equal(isBatch('single username'), false)
  for (const separator of [' ', '\n', '\\', '，', '；', '、', ',', ';']) {
    assert.equal(isBatch('first@example.org' + separator + 'second@example.org'), true)
  }
})

test('copy preview preserves empty columns, strips line breaks and never uses raw credentials', () => {
  const row = {
    email: 'a@example.org', account_id: 'acct', user_id: '', type: 'te\nam', client_id: 'client',
    has_password: false, has_refresh_token: true, password: 'never-copy', refresh_token: 'private',
  }
  assert.equal(profileLine(row, 'profile'), 'a@example.org----acct--------team')
  assert.equal(profileLine(row, 'email'), 'a@example.org')
  assert.equal(profileLine(row, 'auth'), 'a@example.org--------client----••••••••')
})

test('archived group paths are displayed in order', () => {
  assert.equal(groupLabel({group_path: []}), '未分组')
  assert.equal(groupLabel({group_path: [{name:'大组'}, {name:'子组'}]}), '大组 / 子组')
})
