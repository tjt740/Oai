import { computed, ref, shallowRef, toRef, watch, type Ref } from 'vue'
import { accountsApi, type Account, type AccountListParams, type ClaimStatus, type DirectoryFilters, type EmailMatches } from '@/api/accounts'
import { preferenceKeys, setJsonPreference } from '@/lib/preferences'
import { usePageRuntime } from '@/composables/usePageRuntime'
import { usePagedQuery } from '@/composables/usePageQuery'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { provideAccountSummary } from './accountSummary'
import { savedAccountSort } from './accountSort'
import { searchEmails } from './directoryFilters'
import { useAccountBulkActionsRuntime } from './accountBulkActionsRuntime'
import { useAccountBulkProgressRuntime } from './accountBulkProgressRuntime'
import { useAccountCrudRuntime } from './accountCrudRuntime'
import { useAccountGroupsRuntime } from './accountGroupsRuntime'
import { useAccountImportRuntime } from './accountImportRuntime'
import { useAccountPageLifecycleRuntime, type AccountsViewMode } from './accountPageLifecycleRuntime'
import { useAccountProxyRuntime } from './accountProxyRuntime'
import { useAccountSelectionRuntime } from './accountSelectionRuntime'
import { statusCategory, type AccountStatusFilter } from './viewUtils'

type AccountListStatusFilter = AccountStatusFilter
export type { AccountImportMode } from './accountImportRuntime'

const ACCOUNT_PAGE_SIZE_OPTIONS = [20, 50, 100, 200, 500]
const DEFAULT_PAGE_SIZE = 50
const MAX_PAGE_SIZE = 500
const REFRESH_BATCH_SIZE = 20
const ACCOUNT_LIST_REQUEST_KEY = 'accounts:list'
const ACCOUNT_GROUPS_REQUEST_KEY = 'accounts:groups'
const LIST_RELOAD_TIMER_KEY = 'accounts:list-reload'

function normalizeErrorMessage(error: unknown): string {
  return errorMessage(error)
}

export function useAccountsPage(apiMissing: Ref<AccountListParams['api_missing']>) {
  const loading = ref(false)
  const keyword = ref('')
  const statusFilter = ref<AccountListStatusFilter>('all')
  const groupFilter = ref('all')
  const claimFilter = ref<ClaimStatus | 'all'>('all')
  const directoryFilters = shallowRef<DirectoryFilters>({})
  const emailMatches = shallowRef<EmailMatches | null>(null)
  const sort = shallowRef(savedAccountSort())
  watch(sort, value => setJsonPreference(preferenceKeys.accountsSort, value))
  const pageSize = ref(DEFAULT_PAGE_SIZE)
  const accounts = ref<Account[]>([])
  provideAccountSummary(accounts, async () => {
    if (sort.value || apiMissing.value) await loadData()
  })
  const accountAllTotal = ref(0)
  const viewMode = ref<AccountsViewMode>('list')
  const bulkProgress = useAccountBulkProgressRuntime()
  const toast = useToast()
  const pageRuntime = usePageRuntime('accounts')
  const keywordEmails = computed(() => searchEmails(keyword.value))
  const filters = computed(() => ({
    api_missing: apiMissing.value,
    keyword: keywordEmails.value ? '' : keyword.value.trim(),
    status: statusFilter.value,
    group_id: groupFilter.value,
    claim_status: claimFilter.value,
    ...directoryFilters.value,
    emails: keywordEmails.value ?? directoryFilters.value.emails,
    ...sort.value,
  }))
  const displayedFilters = shallowRef<typeof filters.value>()
  const accountListQuery = usePagedQuery({
    runtime: pageRuntime,
    key: ACCOUNT_LIST_REQUEST_KEY,
    pageSize,
    loading,
    errorMessage: '加载失败',
    fetch: async ({ page, pageSize: size }) => {
      const requestedFilters = filters.value
      const response = await accountsApi.list({ page, page_size: size, ...requestedFilters })
      return { ...response, requestedFilters }
    },
    resolvePage: (res) => res.page,
    resolvePageCount: (res) => {
      const total = Number(res.total ?? res.accounts?.length ?? 0)
      const size = Number(res.page_size ?? pageSize.value)
      if (!Number.isFinite(total) || !Number.isFinite(size) || size <= 0) return 1
      return Math.max(1, Math.ceil(total / size))
    },
    resolveTotal: (res) => res.total ?? res.accounts?.length ?? 0,
    apply: (res) => {
      pageRuntime.clearTimer('accounts:claim-deadline')
      if (res.claim_refresh_ms != null) {
        const delay = Math.min(2_147_483_647, Math.max(100, res.claim_refresh_ms))
        pageRuntime.setTimer('accounts:claim-deadline', delay, () => void loadData())
      }
      displayedFilters.value = res.requestedFilters
      emailMatches.value = res.batch ?? null
      accountAllTotal.value = Number(res.all_total ?? 0)
      accountSelection.pruneToCurrentAccounts(res.accounts)
      accounts.value = res.accounts
    },
  })
  const filteredAccounts = computed(() => accounts.value)

  const currentPage = accountListQuery.currentPage
  const accountListTotal = accountListQuery.total
  const pageCount = accountListQuery.pageCount

  const pagedAccounts = computed(() => accounts.value)

  const statusFilterOptions = [
    { label: '全部状态', value: 'all' },
    { label: '正常', value: 'normal' },
    { label: '限流', value: 'limited' },
    { label: '异常', value: 'abnormal' },
    { label: '禁用', value: 'disabled' },
  ] as const

  const groupFilterOptions = computed(() => [
    { label: '全部账号组', value: 'all' },
    { label: '未分组', value: '__ungrouped__' },
    ...accountGroups.value.map((group) => ({
      label: `${group.enabled === false ? '停用 · ' : ''}${group.name || group.id}`,
      value: group.id,
    })),
  ])

  const abnormalAccountIds = computed(() => (
    accounts.value
      .filter((item) => statusCategory(item) === 'abnormal')
      .map((item) => item.id)
  ))

  const abnormalAccountCount = computed(() => abnormalAccountIds.value.length)
  const accountSelection = useAccountSelectionRuntime({
    accounts,
    pagedAccounts,
  })
  const selectedIds = accountSelection.selectedIds
  const selectedCount = accountSelection.selectedCount
  const allVisibleSelected = accountSelection.allVisibleSelected
  const batchBusy = bulkProgress.batchBusy
  const batchActionLabel = bulkProgress.batchActionLabel
  const showRefreshProgress = bulkProgress.showRefreshProgress
  const refreshProgressTitle = bulkProgress.refreshProgressTitle
  const refreshProgress = bulkProgress.refreshProgress
  const refreshProgressPercent = bulkProgress.refreshProgressPercent
  const refreshProgressMetricLabel = bulkProgress.refreshProgressMetricLabel
  const refreshProgressMetricValue = bulkProgress.refreshProgressMetricValue
  const refreshProgressStatusText = bulkProgress.refreshProgressStatusText
  const canStopRefreshProgress = bulkProgress.canStopRefreshProgress
  const bulkStopRequested = bulkProgress.bulkStopRequested

  function setError(prefix: string, error: unknown, notify = true) {
    const message = normalizeErrorMessage(error)
    if (notify) toast.error(`${prefix}: ${message}`)
  }

  const accountGroupsRuntime = useAccountGroupsRuntime({
    runtime: pageRuntime,
    requestKey: ACCOUNT_GROUPS_REQUEST_KEY,
    groupFilter,
    loadData,
    setError,
  })
  const accountGroups = accountGroupsRuntime.accountGroups
  const proxyGroups = accountGroupsRuntime.proxyGroups
  const accountGroupsLoading = accountGroupsRuntime.accountGroupsLoading
  const showAccountGroupsModal = accountGroupsRuntime.showAccountGroupsModal
  const accountGroupSaving = accountGroupsRuntime.accountGroupSaving
  const editingAccountGroupId = accountGroupsRuntime.editingAccountGroupId
  const selectedBindGroupId = accountGroupsRuntime.selectedBindGroupId
  const accountGroupForm = accountGroupsRuntime.accountGroupForm
  const accountGroupOptions = accountGroupsRuntime.accountGroupOptions
  const accountGroupProxyOptions = accountGroupsRuntime.accountGroupProxyOptions
  const bindAccountGroupOptions = accountGroupsRuntime.bindAccountGroupOptions
  const accountGroupProxyMode = accountGroupsRuntime.accountGroupProxyMode
  const selectedAccountGroupProxyGroupId = accountGroupsRuntime.selectedAccountGroupProxyGroupId
  const accountGroupCustomProxyInput = accountGroupsRuntime.accountGroupCustomProxyInput
  const accountGroupProxyPreview = accountGroupsRuntime.accountGroupProxyPreview
  const applyAccountGroupsPayload = accountGroupsRuntime.applyAccountGroupsPayload
  const loadAccountGroups = accountGroupsRuntime.loadAccountGroups
  const resetAccountGroupForm = accountGroupsRuntime.resetAccountGroupForm
  const openAccountGroupsModal = accountGroupsRuntime.openAccountGroupsModal
  const closeAccountGroupsModal = accountGroupsRuntime.closeAccountGroupsModal
  const editAccountGroup = accountGroupsRuntime.editAccountGroup
  const saveAccountGroup = accountGroupsRuntime.saveAccountGroup
  const deleteAccountGroup = accountGroupsRuntime.deleteAccountGroup
  const setAccountGroupProxyMode = accountGroupsRuntime.setAccountGroupProxyMode
  const selectAccountGroupProxyGroup = accountGroupsRuntime.selectAccountGroupProxyGroup
  const setAccountGroupCustomProxyInput = accountGroupsRuntime.setAccountGroupCustomProxyInput

  const accountCrud = useAccountCrudRuntime({
    loadData,
    loadAccountGroups,
    normalizeErrorMessage,
    setError,
  })
  const saving = accountCrud.saving
  const showModal = accountCrud.showModal
  const editingId = accountCrud.editingId
  const refreshingAccountId = accountCrud.refreshingAccountId
  const accountStatusOptions = accountCrud.accountStatusOptions
  const form = accountCrud.form

  const accountProxyRuntime = useAccountProxyRuntime({
    proxyGroups,
    proxyValue: toRef(form, 'proxy'),
    setError,
  })
  const proxyTesting = accountProxyRuntime.proxyTesting
  const proxyMode = accountProxyRuntime.proxyMode
  const accountProxyModeOptions = accountProxyRuntime.accountProxyModeOptions
  const proxyGroupOptions = accountProxyRuntime.proxyGroupOptions
  const selectedProxyGroupId = accountProxyRuntime.selectedProxyGroupId
  const customProxyInput = accountProxyRuntime.customProxyInput
  const accountProxyPreview = accountProxyRuntime.accountProxyPreview
  const setProxyMode = accountProxyRuntime.setProxyMode
  const selectProxyGroup = accountProxyRuntime.selectProxyGroup
  const setCustomProxyInput = accountProxyRuntime.setCustomProxyInput
  const testAccountProxy = accountProxyRuntime.testAccountProxy
  accountCrud.setProxyControlsSync(accountProxyRuntime.syncProxyControlsFromValue)


  const accountImport = useAccountImportRuntime({
    bulkProgress,
    normalizeErrorMessage,
    setError,
    loadData,
  })
  const importBusy = accountImport.importBusy
  const showImportModal = accountImport.showImportModal
  const importMode = accountImport.importMode
  const importModeOptions = accountImport.importModeOptions
  const oauthEmailHint = accountImport.oauthEmailHint
  const oauthCallbackText = accountImport.oauthCallbackText
  const oauthSessionId = accountImport.oauthSessionId
  const oauthAuthorizeUrl = accountImport.oauthAuthorizeUrl
  const oauthRedirectUriPrefix = accountImport.oauthRedirectUriPrefix
  const manualTokenText = accountImport.manualTokenText
  const sessionJsonText = accountImport.sessionJsonText

  const accountBulkActions = useAccountBulkActionsRuntime({
    bulkProgress,
    accountSelection,
    accounts,
    accountGroups,
    proxyGroups,
    selectedBindGroupId,
    accountAllTotal,
    accountListTotal,
    refreshBatchSize: REFRESH_BATCH_SIZE,
    normalizeErrorMessage,
    setError,
    loadData,
    applyAccountGroupsPayload,
  })
  const refreshAllAccounts = accountBulkActions.refreshAllAccounts
  const refreshSelectedAccounts = accountBulkActions.refreshSelectedAccounts
  const requestStopRefreshProgress = accountBulkActions.requestStopRefreshProgress
  const runBulkAction = accountBulkActions.runBulkAction
  const bindSelectedAccountsToGroup = accountBulkActions.bindSelectedAccountsToGroup

  async function copyAccountToken(item: Account) {
    const token = String(item.access_token || item.cookie || '').trim()
    if (!token) {
      toast.warning('当前账号没有可复制的 Token')
      return
    }

    try {
      await navigator.clipboard.writeText(token)
      toast.success('Token 已复制')
    } catch (error) {
      setError('复制 Token 失败', error)
    }
  }

  async function loadData(_options?: { silentErrorToast?: boolean }) {
    // The list renders its own retry state, including for background refreshes.
    await accountListQuery.load()
  }

  const isSelected = accountSelection.isSelected
  const toggleSelect = accountSelection.toggleSelect
  const clearSelection = accountSelection.clearSelection
  const toggleSelectAllVisible = accountSelection.toggleSelectAllVisible

  const setImportMode = accountImport.setImportMode
  const openImportModal = accountImport.openImportModal
  const closeImportModal = accountImport.closeImportModal
  const importManualTokenText = accountImport.importManualTokenText
  const importTokenTextFile = accountImport.importTokenTextFile
  const importSessionJson = accountImport.importSessionJson
  const startOAuthLogin = accountImport.startOAuthLogin
  const openOAuthAuthorizeUrl = accountImport.openOAuthAuthorizeUrl
  const copyOAuthAuthorizeUrl = accountImport.copyOAuthAuthorizeUrl
  const finishOAuthLogin = accountImport.finishOAuthLogin

  function closeRefreshProgress() {
    bulkProgress.close()
  }

  const openCreateModal = accountCrud.openCreateModal
  const openEditModal = accountCrud.openEditModal
  const closeModal = accountCrud.closeModal
  const saveAccount = accountCrud.saveAccount
  const toggleEnabled = accountCrud.toggleEnabled
  const refreshToken = accountCrud.refreshToken
  const removeAccount = accountCrud.removeAccount

  const pageLifecycle = useAccountPageLifecycleRuntime({
    runtime: pageRuntime,
    viewMode,
    pageSize,
    currentPage,
    filters,
    pageSizeDefault: DEFAULT_PAGE_SIZE,
    maxPageSize: MAX_PAGE_SIZE,
    reloadTimerKey: LIST_RELOAD_TIMER_KEY,
    loadData,
    loadGroups: loadAccountGroups,
    invalidateData: accountListQuery.invalidate,
    invalidateGroups: accountGroupsRuntime.invalidate,
    clearSelection,
    shouldSkipRefresh: () => Boolean(
      showModal.value ||
      showImportModal.value ||
      showAccountGroupsModal.value ||
      saving.value ||
      batchBusy.value ||
      importBusy.value ||
      accountGroupsLoading.value ||
      accountGroupSaving.value,
    ),
  })
  const setViewMode = pageLifecycle.setViewMode

  return {
    loading: computed(() => loading.value || (!accountListQuery.error.value && displayedFilters.value !== filters.value)),
    listError: accountListQuery.error,
    saving,
    showModal,
    filters,
    directoryFilters,
    emailMatches,
    keyword,
    statusFilter,
    groupFilter,
    claimFilter,
    sort,
    statusFilterOptions,
    groupFilterOptions,
    editingId,
    accounts,
    accountListTotal,
    accountAllTotal,
    selectedIds,
    selectedCount,
    abnormalAccountCount,
    allVisibleSelected,
    currentPage,
    pageSize,
    pageSizeOptions: ACCOUNT_PAGE_SIZE_OPTIONS,
    maxPageSize: MAX_PAGE_SIZE,
    pageCount,
    batchBusy,
    batchActionLabel,
    viewMode,
    refreshingAccountId,
    importBusy,
    showImportModal,
    importMode,
    importModeOptions,
    oauthEmailHint,
    oauthCallbackText,
    oauthSessionId,
    oauthAuthorizeUrl,
    oauthRedirectUriPrefix,
    manualTokenText,
    sessionJsonText,
    accountGroups,
    proxyGroups,
    accountGroupsLoading,
    showAccountGroupsModal,
    accountGroupSaving,
    editingAccountGroupId,
    accountGroupForm,
    accountGroupOptions,
    accountGroupProxyOptions,
    bindAccountGroupOptions,
    selectedBindGroupId,
    proxyTesting,
    proxyMode,
    accountGroupProxyMode,
    accountProxyModeOptions,
    proxyGroupOptions,
    selectedProxyGroupId,
    customProxyInput,
    selectedAccountGroupProxyGroupId,
    accountGroupCustomProxyInput,
    accountProxyPreview,
    accountGroupProxyPreview,
    showRefreshProgress,
    refreshProgressTitle,
    refreshProgress,
    refreshProgressPercent,
    refreshProgressMetricLabel,
    refreshProgressMetricValue,
    refreshProgressStatusText,
    canStopRefreshProgress,
    bulkStopRequested,
    accountStatusOptions,
    form,
    filteredAccounts,
    pagedAccounts,
    setViewMode,
    isSelected,
    toggleSelect,
    clearSelection,
    toggleSelectAllVisible,
    setImportMode,
    openImportModal,
    closeImportModal,
    loadAccountGroups,
    openAccountGroupsModal,
    closeAccountGroupsModal,
    resetAccountGroupForm,
    editAccountGroup,
    saveAccountGroup,
    deleteAccountGroup,
    testAccountProxy,
    setProxyMode,
    selectProxyGroup,
    setCustomProxyInput,
    setAccountGroupProxyMode,
    selectAccountGroupProxyGroup,
    setAccountGroupCustomProxyInput,
    importManualTokenText,
    importTokenTextFile,
    importSessionJson,
    startOAuthLogin,
    openOAuthAuthorizeUrl,
    copyOAuthAuthorizeUrl,
    finishOAuthLogin,
    refreshAllAccounts,
    refreshSelectedAccounts,
    requestStopRefreshProgress,
    closeRefreshProgress,
    loadData,
    copyAccountToken,
    openCreateModal,
    openEditModal,
    closeModal,
    saveAccount,
    toggleEnabled,
    refreshToken,
    removeAccount,
    runBulkAction,
    bindSelectedAccountsToGroup,
  }
}
