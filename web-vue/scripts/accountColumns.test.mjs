import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  accountVisibleColumns, normalizeAccountColumnOrder, ACCOUNT_COLUMN_MAP,
  DEFAULT_ACCOUNT_COLUMN_ORDER, DEFAULT_VISIBLE_COLUMNS,
} from '../src/views/accounts/accountColumns.ts'

test('claim is shown by default next to the compact columns, network and group are optional', () => {
  const columns = accountVisibleColumns(null, null)
  assert.deepEqual(columns, DEFAULT_VISIBLE_COLUMNS)
  assert.deepEqual(columns.slice(0, 4), ['email', 'status', 'type', 'claim_status'])
  assert.ok(!columns.includes('login_network') && !columns.includes('group'))
  assert.ok(ACCOUNT_COLUMN_MAP.email.width > 180 && ACCOUNT_COLUMN_MAP.status.width < 76)
  assert.ok(ACCOUNT_COLUMN_MAP.type.width >= 84, 'leave room for Enterprise and Pro 500 including badge and cell padding')
})

test('old layouts get the new tag while custom fields, order and explicit opt-outs survive', () => {
  const previous = DEFAULT_ACCOUNT_COLUMN_ORDER.filter(key => key !== 'claim_status')
  const oldDefaults = [...DEFAULT_VISIBLE_COLUMNS.filter(key => key !== 'claim_status'), 'login_network', 'group']
  assert.deepEqual(accountVisibleColumns(previous, oldDefaults), DEFAULT_VISIBLE_COLUMNS)
  const custom = ['email', 'group', ...previous.filter(key => !['email', 'group'].includes(key))]
  const visible = accountVisibleColumns(custom, ['email', 'group', 'type'])
  assert.deepEqual(visible, ['email', 'group', 'type', 'claim_status'])
  const saved = normalizeAccountColumnOrder(custom)
  assert.deepEqual(accountVisibleColumns(saved, ['email', 'login_network', 'group']), ['email', 'group', 'login_network'])
})
