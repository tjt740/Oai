import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { accountDataApi, type ProfilePage, type ProfileQuery, type ProfileRow } from '@/api/accountData'
import { useToast } from '@/composables/useToast'
import { authLabel, copyOptions, initialQuery, isBatch, profileLine, writeClipboard } from './profileView'

export function useAccountData() {
  const toast = useToast()
  const draft = ref(initialQuery())
  let applied = initialQuery()
  const page = ref(1)
  const pageSize = ref(100)
  const total = ref(0)
  const rows = shallowRef<ProfileRow[]>([])
  const batch = shallowRef<ProfilePage['batch']>(null)
  const filters = shallowRef<ProfilePage['filters']>({ owners: [], groups: [], auth_types: [] })
  const loading = ref(true)
  const error = ref('')
  const selected = ref(new Set<string>())
  const copying = ref(false)
  const format = ref('profile')
  const showLine = ref(true)
  const formatHint = computed(() => copyOptions.find(item => item.value === format.value)?.hint)
  const effectiveStatus = computed(() => draft.value.status ?? (isBatch(draft.value.search) ? 'all' : 'normal'))
  const ownerOptions = computed(() => [
    { label: '全部创建人', value: '' },
    ...filters.value.owners.map(value => ({ label: value || '历史数据', value: ':' + value })),
  ])
  const groupOptions = computed(() => [
    { label: '全部账号组', value: '' }, { label: '未分组', value: ':' },
    ...filters.value.groups.map(({ label, value }) => ({ label, value: ':' + value })),
  ])
  const authOptions = computed(() => [
    { label: '全部认证方式', value: '' },
    ...filters.value.auth_types.map(value => ({ label: authLabel(value), value })),
  ])
  const selectedHere = computed(() => rows.value.filter(row => selected.value.has(row.id)).length)
  const allChecked = computed(() => !!rows.value.length && rows.value.length === selectedHere.value)
  let listRequest: AbortController | undefined
  let copyRequest: AbortController | undefined

  function toggle(id: string, checked: boolean) {
    if (checked) selected.value.add(id)
    else selected.value.delete(id)
  }

  function togglePage(checked: boolean) {
    rows.value.forEach(row => toggle(row.id, checked))
  }

  async function load(nextPage = page.value, size = pageSize.value) {
    listRequest?.abort()
    copyRequest?.abort()
    const controller = listRequest = new AbortController()
    loading.value = true
    rows.value = []
    batch.value = null
    error.value = ''
    pageSize.value = size
    page.value = nextPage
    try {
      const data = await accountDataApi.list(applied, nextPage, size, controller.signal)
      if (controller.signal.aborted) return
      rows.value = data.items
      batch.value = data.batch
      total.value = data.total
      page.value = data.page
      filters.value = data.filters
    } catch (err) {
      if (controller.signal.aborted) return
      const status = (err as { status?: number })?.status
      error.value = status === 404 || status === 405
        ? '当前服务没有加载账号资料接口，请检查后端版本。'
        : err instanceof Error ? err.message : '账号资料加载失败'
      selected.value.clear()
      filters.value = { owners: [], groups: [], auth_types: [] }
      total.value = 0
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  }

  function apply() {
    const { start_date, end_date } = draft.value
    if (start_date && end_date && start_date > end_date) {
      toast.error('开始日期不能晚于结束日期')
      return
    }
    selected.value.clear()
    applied = { ...draft.value, start_date: start_date || null, end_date: end_date || null }
    void load(1)
  }

  function reset() {
    draft.value = initialQuery()
    apply()
  }

  function onSearch(event: Event) {
    const input = event.target as HTMLTextAreaElement
    draft.value.search = input.value
    if ((event as InputEvent).inputType === 'insertFromPaste' && isBatch(input.value)) apply()
  }

  function onEnter(event: KeyboardEvent) {
    if (event.shiftKey || event.isComposing) return
    event.preventDefault()
    apply()
  }

  function setStatus(value: string | string[]) {
    draft.value.status = String(value) as ProfileQuery['status']
  }

  async function copy(ids: string[]) {
    if (copying.value || loading.value || !ids.length) return
    if (ids.length > 5000) return toast.warning('一次最多复制 5000 个账号')
    copying.value = true
    const controller = copyRequest = new AbortController()
    const mode = format.value
    try {
      const { items } = await accountDataApi.copy(ids, controller.signal)
      if (controller.signal.aborted) return
      const lines = items.map(row => profileLine(row, mode)).filter(Boolean)
      if (!lines.length) return toast.warning('所选账号没有记录邮箱')
      await writeClipboard(lines.join('\n'))
      const skipped = items.length - lines.length
      toast.success(`已复制 ${lines.length} 条` + (skipped ? `，跳过 ${skipped} 条无邮箱记录` : ''))
    } catch (err) {
      if (!controller.signal.aborted) toast.error(err instanceof Error ? err.message : '复制失败')
    } finally {
      copying.value = false
    }
  }

  onMounted(() => void load())
  onBeforeUnmount(() => {
    listRequest?.abort()
    copyRequest?.abort()
  })

  return {
    draft, page, pageSize, total, rows, batch, loading, error, selected, format, formatHint, showLine, copying,
    ownerOptions, groupOptions, authOptions, effectiveStatus, selectedHere, allChecked,
    apply, reset, load, toggle, togglePage, onSearch, onEnter, setStatus, copy,
  }
}
