import assert from 'node:assert/strict'
import { test } from 'node:test'
import { localMinute, parseEmails, rangeLabel, searchEmails, timeRange } from '../src/views/accounts/directoryFilters.ts'
import { originalRows } from '../src/views/accounts/profileExport.ts'

test('email lookup keeps the first spelling, ignores empty lines and reports invalid lines', () => {
  const parsed = parseEmails(' A@example.test \r\n\r\na@example.test\nother@example.test ')
  assert.deepEqual(parsed, { emails: ['A@example.test', 'other@example.test'], duplicates: 1, error: '' })
  assert.match(parseEmails('a@example.test\nb@example.test invalid').error, /第 2 行/)
  assert.match(parseEmails(Array.from({ length: 10001 }, (_, i) => i + '@example.test').join('\n')).error, /10000/)
})

test('bulk lookup accepts pasted mailbox separators and deduplicates case insensitively', () => {
  for (const separator of ['\n', '\r\n', ' ', '\t', ',', '，', ';', '；', '、', '\\\n']) {
    assert.deepEqual(parseEmails(` A@example.test${separator}b@example.test${separator}a@EXAMPLE.test `), {
      emails: ['A@example.test', 'b@example.test'], duplicates: 1, error: '',
    })
    assert.deepEqual(searchEmails(`A@example.test${separator}b@example.test`), ['A@example.test', 'b@example.test'])
  }
  assert.deepEqual(searchEmails('a@example.test a@EXAMPLE.test'), ['a@example.test'])
})

test('ordinary keywords and malformed lists never become a partial batch query', () => {
  for (const text of ['', 'one@example.test', 'one@example.test Plus', 'Plus normal', '1.2.3.4',
    'a@example.test,invalid,b@example.test', 'a@@example.test b@example.test']) {
    assert.equal(searchEmails(text), undefined, text)
  }
  assert.match(parseEmails('a@example.test\nwrong, b@example.test; bad\nc@example.test').error, /第 2 行/)
})

test('local time selection includes both displayed minutes and crosses midnight', () => {
  const start = '2026-01-01T23:59'
  const end = '2026-01-02T00:00'
  const range = timeRange(start, end)
  assert.equal(localMinute(range.created_from), start)
  assert.equal(localMinute(range.created_until), '2026-01-02T00:01')
  assert.equal(rangeLabel(range), '2026-01-01 23:59 至 2026-01-02 00:00')
  assert.equal(rangeLabel(timeRange(end, end)), '2026-01-02 00:00 至 00:00')
  assert.deepEqual(timeRange(start, ''), { created_from: range.created_from })
  assert.deepEqual(timeRange('', end), { created_until: range.created_until })
})

test('original text keeps the supplied fields in directory order and skips ambiguous rows', () => {
  const source = ['a@test----alpha----extra', 'b@test|beta', 'c@test,entry', 'C@test,other', 'd@test\tmore'].join('\r\n')
  assert.deepEqual(originalRows(source, ['B@test', 'a@test', 'c@test', 'missing@test', '']), {
    text: 'b@test|beta\na@test----alpha----extra', count: 2, skipped: 3, format: 'txt',
  })
  assert.equal(originalRows('a@test:one\nb@test two', ['b@test']).text, 'b@test two')
})

test('original JSON keeps complete matching objects and cannot silently fall back to TXT', () => {
  const rows = [{ email: 'a@test', note: 'draft', tags: [2] }, { email: 'ba@test' }]
  const result = originalRows(JSON.stringify(rows), ['A@test'])
  assert.equal(result.format, 'json')
  assert.deepEqual(JSON.parse(result.text), [rows[0]])
  assert.throws(() => originalRows('[broken', ['a@test']), /JSON/)
})
