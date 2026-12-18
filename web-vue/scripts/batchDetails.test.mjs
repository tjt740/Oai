import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nextTick, reactive } from 'vue'
import { directoryEmails, importLabel, useBatchDetails } from '../src/views/accounts/batchDetails.ts'

function batch(count, id = 'first') {
  const items = Array.from({ length: count }, (_, index) => ({
    index, email: `row-${index}@example.test`, state: 'running', result: null,
  }))
  return { id, items }
}

test('refresh preserves the expanded row on page two, including at completion', async () => {
  const props = reactive({ task: batch(12), filter: 'all' })
  const view = useBatchDetails(props)
  view.changePage(2)
  view.selected.value = 11
  for (const imported of [false, true]) {
    const next = batch(12)
    next.items[11].state = 'success'
    next.items[11].result = { imported }
    props.task = next
    await nextTick()
    assert.equal(view.page.value, 2)
    assert.equal(view.selected.value, 11)
    assert.equal(view.visible.value.at(-1).result.imported, imported)
  }
  props.task = batch(12, 'second')
  await nextTick()
  assert.equal(view.page.value, 1)
  assert.equal(view.selected.value, null)
})

test('a row leaving a live filter stays open until the user closes it or navigates', async () => {
  const props = reactive({ task: batch(11), filter: 'running' })
  const view = useBatchDetails(props)
  view.changePage(2)
  view.selected.value = 10
  props.task.items[10].state = 'failed'
  await nextTick()
  assert.equal(view.page.value, 1)
  assert.equal(view.matched.value.length, 10)
  assert.equal(view.pinned.value.index, 10)
  assert.equal(view.visible.value.length, 11)
  view.selected.value = null
  assert.equal(view.visible.value.length, 10)
  view.selected.value = 0
  props.filter = 'all'
  await nextTick()
  assert.equal(view.selected.value, null)
  view.selected.value = 0
  view.changePage(2)
  assert.equal(view.selected.value, null)
})

test('both outcomes appear as addresses only until a saved row replaces them', () => {
  const { items } = batch(9)
  items.forEach((item, i) => {
    item.state = i === 0 || i === 3 ? 'success' : 'failed'
    item.result = { imported: i < 2, extra: 'ignored' }
  })
  assert.deepEqual(directoryEmails(items, [], ''), items.map(item => item.email))
  assert.equal(importLabel(items[1]), '已提交')
  assert.equal(importLabel(items[3]), '未确认导入')
  assert.deepEqual(directoryEmails(items, items.slice(0, 2), ''), items.slice(2).map(item => item.email))
  assert.deepEqual(directoryEmails(items, items, ''), [])
})

test('directory rows respect email search and ignore case, whitespace and duplicate addresses', () => {
  const rows = [{ email: ' A@example.test ' }, { email: 'a@example.test' }, { email: 'b@example.test' }]
  assert.deepEqual(directoryEmails(rows, [], ''), ['A@example.test', 'b@example.test'])
  assert.deepEqual(directoryEmails(rows, [{ email: 'A@EXAMPLE.TEST' }], ''), ['b@example.test'])
  assert.deepEqual(directoryEmails(rows, [], 'B@ TEST'), ['b@example.test'])
  assert.deepEqual(directoryEmails(rows, [], 'unmatched'), [])
  assert.deepEqual(directoryEmails([{ email: 'invalid' }, { email: 'a@example.test----extra' }], [], ''), [])
})
