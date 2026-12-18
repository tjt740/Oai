import { watch, type Ref } from 'vue'

import type { AccountSort } from '@/api/accounts'
import { connectAccountEvents } from '@/api/accountEvents'
import { usePageDebouncedAction } from '@/composables/usePageQuery'
import type { PageRuntime } from '@/composables/usePageRuntime'
import {
  getNumberPreference,
  preferenceKeys,
  setNumberPreference,
} from '@/lib/preferences'

export type AccountsViewMode = 'list' | 'split' | 'cards'

type AccountPageLifecycleRuntimeOptions = {
  runtime: PageRuntime
  viewMode: Ref<AccountsViewMode>
  pageSize: Ref<number>
  currentPage: Ref<number>
  keyword: Ref<string>
  statusFilter: Ref<string>
  groupFilter: Ref<string>
  sort: Ref<AccountSort | null>
  pageSizeDefault: number
  maxPageSize: number
  reloadTimerKey: string
  loadData: (options?: { silentErrorToast?: boolean }) => Promise<void> | void
  loadGroups: (options?: { silentErrorToast?: boolean }) => Promise<void> | void
  invalidateData: () => void
  invalidateGroups: () => void
  clearSelection: () => void
  shouldSkipRefresh: () => boolean
}

export function useAccountPageLifecycleRuntime(options: AccountPageLifecycleRuntimeOptions) {
  let ready = false
  const listReloadDebounce = usePageDebouncedAction({
    runtime: options.runtime,
    key: options.reloadTimerKey,
    delayMs: 0,
    shouldRun: () => ready,
    action: () => {
      void options.loadData({ silentErrorToast: true })
    },
  })

  function scheduleListReload(delay = 0) {
    listReloadDebounce.schedule(delay)
  }

  function clearListReloadTimer() {
    listReloadDebounce.clear()
  }

  function applyPreferences() {
    options.pageSize.value = getNumberPreference(preferenceKeys.accountsPageSize, options.pageSizeDefault, {
      min: 1,
      max: options.maxPageSize,
    })
  }

  function setViewMode(mode: AccountsViewMode) {
    options.viewMode.value = mode
  }

  function invalidate() {
    options.invalidateData()
    options.invalidateGroups()
    clearListReloadTimer()
  }

  async function refresh(silentErrorToast = true) {
    await Promise.all([
      options.loadData({ silentErrorToast }),
      options.loadGroups({ silentErrorToast }),
    ])
  }

  let stopAccountEvents: (() => void) | null = null
  let accountEventsOpened = false
  let accountEventsConnected = false

  function startAccountEvents() {
    if (stopAccountEvents) return
    accountEventsOpened = false
    stopAccountEvents = connectAccountEvents({
      onOpen: () => {
        // A reconnect may have missed events, so reconcile immediately.
        if (accountEventsOpened) scheduleListReload()
        accountEventsOpened = true
      },
      onChange: () => scheduleListReload(100),
      onStatus: connected => { accountEventsConnected = connected },
    })
    options.runtime.setInterval('accounts:event-fallback', 15000, () => {
      if (!accountEventsConnected) scheduleListReload()
    })
  }

  function stopEvents() {
    stopAccountEvents?.()
    stopAccountEvents = null
    accountEventsConnected = false
    accountEventsOpened = false
  }

  watch(
    [options.keyword, options.statusFilter, options.groupFilter, options.sort],
    ([keyword], [previousKeyword]) => {
      options.invalidateData()
      clearListReloadTimer()
      options.clearSelection()
      if (options.currentPage.value !== 1) {
        options.currentPage.value = 1
        return
      }
      scheduleListReload(keyword === previousKeyword ? 0 : 200)
    },
  )

  watch(options.pageSize, () => {
    if (!ready) return
    setNumberPreference(preferenceKeys.accountsPageSize, options.pageSize.value)
    options.clearSelection()
    if (options.currentPage.value !== 1) {
      options.currentPage.value = 1
      return
    }
    scheduleListReload()
  }, { flush: 'sync' })

  watch(options.currentPage, () => {
    options.clearSelection()
  })

  options.runtime.onActivate(({ initial }) => {
    startAccountEvents()
    if (initial) {
      applyPreferences()
      ready = true
      void refresh(true)
      return
    }
    if (options.shouldSkipRefresh()) return
    void refresh(true)
  })

  options.runtime.onDeactivate(() => {
    stopEvents()
    invalidate()
  })

  options.runtime.onHide(() => {
    stopEvents()
    invalidate()
  })

  options.runtime.onShow(() => {
    if (!ready) return
    startAccountEvents()
    if (options.shouldSkipRefresh()) return
    void refresh(true)
  })

  return {
    setViewMode,
    scheduleListReload,
    clearListReloadTimer,
    invalidate,
    refresh,
  }
}
