import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import apiClient, { getAuthToken } from '@/api/client'
import { useToast } from '@/composables/useToast'

export interface BalanceTask {
  id: string; total: number; processed: number; success: number; failed: number
  done: boolean; started_at: number; finished_at: number | null
  errors: { email: string; error: string }[]
}
export const useBalanceRefreshStore = defineStore('balance-refresh', () => {
  const task = ref<BalanceTask | null>(null)
  const submitting = ref(false)
  const syncError = ref('')
  const rows = ref(new Set<string>())
  const busy = computed(() => submitting.value || Boolean(task.value && !task.value.done))
  let timer: ReturnType<typeof setTimeout> | undefined
  let polling: Promise<void> | undefined
  let generation = 0
  function reset() {
    generation++
    clearTimeout(timer)
    task.value = null
    submitting.value = false
    syncError.value = ''
    rows.value.clear()
  }
  function apply(next: BalanceTask | null) {
    const completed = next?.done && task.value?.id === next.id && !task.value.done
    if (!next && task.value && !task.value.done) useToast().warning('任务已失效或服务已重启，请重新刷新余额')
    task.value = next
    syncError.value = ''
    if (completed && next) {
      const toast = useToast()
      const message = `成功 ${next.success} 个，失败 ${next.failed} 个`
      if (next.failed) toast.warning(message + '，可展开查看失败记录', '余额刷新完成', 6000)
      else toast.success(message, '余额刷新完成', 6000)
    }
  }
  async function sync() {
    if (polling) return polling
    if (!getAuthToken()) { reset(); return }
    const token = getAuthToken(), version = generation
    clearTimeout(timer)
    polling = (async () => {
      try {
        const response = await apiClient.get<never, { task: BalanceTask | null }>('/api/accounts/balances/progress', { timeout: 15000 })
        if (version === generation && token === getAuthToken()) apply(response.task)
      } catch (e) {
        if (version !== generation) return
        if ([401, 403].includes((e as { status: number }).status)) { reset(); return }
        syncError.value = '进度暂未同步，正在重新连接'
      } finally {
        polling = undefined
        if (version === generation && (task.value && !task.value.done || syncError.value)) {
          timer = setTimeout(() => void sync(), document.hidden ? 10000 : syncError.value ? 5000 : 2000)
        }
      }
    })()
    return polling
  }
  async function start(scope: 'all' | 'missing' = 'all') {
    if (busy.value || rows.value.size) return
    submitting.value = true
    const token = getAuthToken(), version = generation
    try {
      if (polling) await polling
      clearTimeout(timer)
      const next = await apiClient.post<never, BalanceTask>('/api/accounts/balances/refresh', undefined, {
        timeout: 20000,
        params: scope === 'missing' ? { missing_only: true } : undefined,
      })
      if (version === generation && token === getAuthToken()) {
        apply(next)
        timer = setTimeout(() => void sync(), 300)
      }
    } catch (e) {
      if (version !== generation) return
      await sync()
      if (!task.value || task.value.done) useToast().error(e instanceof Error ? e.message : '请稍后重试', '余额刷新未能开始')
    } finally {
      if (version === generation) submitting.value = false
    }
  }
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && task.value && !task.value.done) void sync()
  })
  return { task, submitting, syncError, busy, rows, start, sync, reset }
})
