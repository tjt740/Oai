import { computed, ref, watch } from 'vue'
import type { LoginTask } from '@/stores/batchLogin'

export type Filter = 'all' | LoginTask['items'][number]['state']
const pageSize = 10

export function useBatchDetails(props: { task: LoginTask; filter: Filter }) {
  const page = ref(1)
  const selected = ref<number | null>(null)
  const matched = computed(() => props.filter === 'all' ? props.task.items
    : props.task.items.filter(item => item.state === props.filter))
  const pages = computed(() => Math.max(1, Math.ceil(matched.value.length / pageSize)))
  const pageRows = computed(() => matched.value.slice((page.value - 1) * pageSize, page.value * pageSize))

  // Keep the open row visible if a refresh moves it out of the current filter or page.
  const pinned = computed(() => {
    if (selected.value === null || pageRows.value.some(item => item.index === selected.value)) return
    return props.task.items.find(item => item.index === selected.value)
  })
  const visible = computed(() => pinned.value
    ? [...pageRows.value, pinned.value].sort((a, b) => a.index - b.index)
    : pageRows.value)

  function changePage(next: number) {
    page.value = next
    selected.value = null
  }
  watch([() => props.task.id, () => props.filter], () => changePage(1))
  watch(pages, value => { page.value = Math.min(page.value, value) })
  return { page, pages, selected, matched, visible, pinned, changePage }
}

// The batch flag records submission. The saved list is authoritative for account counts.
export function importLabel(item: LoginTask['items'][number]) {
  if (item.result?.imported) return '已提交'
  return item.state === 'running' || item.state === 'pending' ? '等待结果' : '未确认导入'
}

export function directoryEmails(
  items: readonly { email: string }[],
  saved: readonly { email?: string | null }[],
  keyword: string,
) {
  const seen = new Set(saved.map(row => row.email?.trim().toLowerCase()))
  const terms = keyword.toLowerCase().trim().split(/\s+/)
  const emails: string[] = []
  for (const item of items) {
    const email = item.email?.trim()
    if (!email || !/^[^@\s]+@[^@\s]+$/.test(email) || email.includes('----')) continue
    const key = email.toLowerCase()
    if (seen.has(key) || !terms.every(term => key.includes(term))) continue
    seen.add(key)
    emails.push(email)
  }
  return emails
}
