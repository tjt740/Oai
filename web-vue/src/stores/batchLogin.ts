import { computed, reactive, ref } from 'vue'
import { defineStore } from 'pinia'
import apiClient, { getAuthToken } from '@/api/client'
import { useToast } from '@/composables/useToast'
import { hideLinks } from '@/lib/proxyDisplay'

export interface LoginResult {
  email: string
  ok: boolean
  plan?: string
  duration_ms: number
  error?: string
  login_ip?: string
  login_socks5?: string
  login_ip_source?: string
  login_network_at?: string
  access_token?: string
  account_id?: string
  proxy?: string
  platform_access_token?: string
  platform_refresh_token?: string
  platform_id_token?: string
  platform_error?: string
  session_token?: string
  cookie_header?: string
  imported?: boolean
  import_error?: string
  saved_account_id?: string
  profile_error?: string
}
export interface LoginTask {
  id: string
  has_input?: boolean
  status: 'running' | 'completed'
  total: number
  completed: number
  success: number
  failed: number
  running: number
  pending: number
  created_at: number
  finished_at: number | null
  items: { index: number; email: string; state: 'pending' | 'running' | 'success' | 'failed'; result: LoginResult | null }[]
}
type BannerMode = 'expanded' | 'collapsed' | 'hidden'
const bannerStorageKey = 'batch-login.banner'
export const useBatchLoginStore = defineStore('batch-login', () => {
  const draft = reactive({
    input: '', proxy: window.localStorage.getItem('batch-login.proxy') || '', concurrency: 5,
    accountProxyOverrides: {} as Record<string, string>,
    accountProxyDrafts: {} as Record<string, string>,
    accountProxyErrors: {} as Record<string, string>,
  })
  const task = ref<LoginTask | null>(null)
  const bannerMode = ref<BannerMode>('expanded')
  const submitting = ref(false)
  const importBusy = ref(false)
  const syncError = ref('')
  const now = ref(Date.now())
  const busy = computed(() => submitting.value || task.value?.status === 'running')
  const results = computed(() => task.value?.items.flatMap(i => i.result ? [i.result] : []) || [])
  let timer: ReturnType<typeof setTimeout> | undefined
  let polling: Promise<void> | undefined
  let ownerToken = ''
  let generation = 0

  function restoreBanner(taskId?: string) {
    bannerMode.value = 'expanded'
    try {
      const saved = JSON.parse(sessionStorage.getItem(bannerStorageKey) || 'null')
      if (taskId && saved?.id === taskId && ['expanded', 'collapsed', 'hidden'].includes(saved.mode)) {
        bannerMode.value = saved.mode
      }
    } catch { /* Display preferences are optional when browser storage is unavailable. */ }
  }
  function setBannerMode(mode: BannerMode) {
    bannerMode.value = mode
    try {
      if (task.value) sessionStorage.setItem(bannerStorageKey, JSON.stringify({ id: task.value.id, mode }))
    } catch { /* Keep the current page usable without browser storage. */ }
  }
  function reset() {
    generation++
    clearTimeout(timer)
    task.value = null
    bannerMode.value = 'expanded'
    try { sessionStorage.removeItem(bannerStorageKey) } catch { /* Browser storage is optional. */ }
    Object.assign(draft, { input: '', proxy: '', concurrency: 5,
      accountProxyOverrides: {}, accountProxyDrafts: {}, accountProxyErrors: {} })
    syncError.value = ''
    submitting.value = false
    importBusy.value = false
    ownerToken = ''
  }
  function apply(next: LoginTask | null) {
    if (next?.id !== task.value?.id) restoreBanner(next?.id)
    const finished = task.value?.id === next?.id && task.value?.status === 'running' && next?.status === 'completed'
    task.value = next
    now.value = Date.now()
    syncError.value = ''
    if (finished && next) {
      const toast = useToast()
      const message = `成功 ${next.success} 个，失败 ${next.failed} 个`
      if (next.failed) toast.warning(message, '登录完成', 6000)
      else toast.success(message, '登录完成', 6000)
    }
  }
  async function sync(latest = false) {
    if (polling) return polling
    if (!getAuthToken()) { reset(); return }
    if (ownerToken && ownerToken !== getAuthToken()) reset()
    ownerToken = getAuthToken()
    const version = generation
    clearTimeout(timer)
    polling = (async () => {
      try {
        const next = latest || !task.value
          ? (await apiClient.get<unknown, { task: LoginTask | null }>('/api/batch-login/tasks/latest', { timeout: 15000 })).task
          : await apiClient.get<unknown, LoginTask>('/api/batch-login/tasks/' + task.value.id, { timeout: 15000 })
        if (version === generation && ownerToken === getAuthToken()) apply(next)
      } catch (e) {
        if (version !== generation) return
        const status = (e as { status?: number }).status
        if (status === 401 || status === 403) { reset(); return }
        if (status === 404 && task.value) {
          task.value = null
          syncError.value = '任务已过期或服务已重启'
        } else syncError.value = '进度暂未同步，正在重新连接'
      } finally {
        polling = undefined
        if (version === generation && (task.value?.status === 'running' || syncError.value)) {
          timer = setTimeout(() => void sync(), document.hidden ? 10000 : syncError.value ? 5000 : 2000)
        }
      }
    })()
    return polling
  }
  async function start(body: unknown) {
    if (busy.value || importBusy.value) return
    submitting.value = true
    if (polling) await polling
    clearTimeout(timer)
    ownerToken = getAuthToken()
    const version = generation
    submitting.value = true
    try {
      const next = await apiClient.post<unknown, LoginTask>('/api/batch-login/tasks', body, { timeout: 20000 })
      if (version === generation && ownerToken === getAuthToken()) {
        apply(next)
        timer = setTimeout(() => void sync(), 300)
      }
    } catch (e) {
      syncError.value = hideLinks(e instanceof Error ? e.message : '任务提交失败')
      // A lost response can still mean the job was accepted.
      await sync(true)
      if (!task.value || task.value.status !== 'running') throw e
    } finally { submitting.value = false }
  }
  async function retryImport() {
    if (!task.value || importBusy.value) return
    const taskId = task.value.id
    const version = generation
    const token = getAuthToken()
    importBusy.value = true
    try {
      const next = await apiClient.post<unknown, LoginTask>('/api/batch-login/tasks/' + taskId + '/import', {}, { timeout: 120000 })
      if (version === generation && token === getAuthToken() && task.value?.id === taskId) apply(next)
    } catch (error) {
      if (version === generation) useToast().error(hideLinks(error instanceof Error ? error.message : '保存失败，请重试'))
    } finally { if (version === generation) importBusy.value = false }
  }
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && task.value?.status === 'running') void sync()
  })
  return { draft, task, bannerMode, setBannerMode, busy, importBusy, results, syncError, now, start, sync, reset, retryImport }
})
