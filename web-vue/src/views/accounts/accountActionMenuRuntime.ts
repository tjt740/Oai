import { computed } from 'vue'
import type { ActionMenuItem } from 'nanocat-ui'

import { actionMenuGroups } from '@/components/ai/menuItems'
import type { AccountBulkAction } from './accountBulkActionsRuntime'
import { ACCOUNT_IMPORT_MODES, type AccountImportMode } from './accountImportRuntime'

type ReadableRef<T> = {
  readonly value: T
}

type WritableRef<T> = {
  value: T
}

type AccountGroupBindOption = {
  label: string
  value: string
}


export type AccountActionMenuItem = ActionMenuItem & {
  children?: AccountActionMenuItem[]
}

type AccountActionMenuRuntimeOptions = {
  selectedCount: ReadableRef<number>
  accountAllTotal: ReadableRef<number>
  accountGroupsLoading: ReadableRef<boolean>
  bindAccountGroupOptions: ReadableRef<readonly AccountGroupBindOption[]>
  selectedBindGroupId: WritableRef<string>
  openExport: () => void
  setClaimed: (claimed: boolean) => Promise<void>
  openCreateModal: () => void
  openImportModal: (mode: AccountImportMode) => void
  openBatchLogin: () => void
  runBulkAction: (action: AccountBulkAction) => Promise<void>
  bindSelectedAccountsToGroup: () => Promise<void>
}

const BIND_ACCOUNT_GROUP_ACTION_PREFIX = 'bind_group:'

const accountBulkActions = new Set<AccountBulkAction>([
  'refresh',
  'enable',
  'disable',
  'delete',
])

function isAccountImportAction(value: string): value is AccountImportMode {
  return ACCOUNT_IMPORT_MODES.some(mode => mode.value === value)
}

function isAccountBulkAction(value: string): value is AccountBulkAction {
  return accountBulkActions.has(value as AccountBulkAction)
}

export function useAccountActionMenuRuntime(options: AccountActionMenuRuntimeOptions) {
  const bindAccountGroupBatchItems = computed<AccountActionMenuItem[]>(() => {
    const disabled = options.selectedCount.value === 0 || options.accountGroupsLoading.value
    const normalOptions = options.bindAccountGroupOptions.value.filter((option) => (
      option.value && option.value !== '__ungrouped__'
    ))
    const ungroupedOptions = options.bindAccountGroupOptions.value.filter((option) => (
      option.value === '__ungrouped__'
    ))
    const children = actionMenuGroups<AccountActionMenuItem>(
      normalOptions.map((option) => ({
        key: `${BIND_ACCOUNT_GROUP_ACTION_PREFIX}${option.value}`,
        label: `绑定到 ${option.label}`,
        disabled,
      })),
      ungroupedOptions.map((option) => ({
        key: `${BIND_ACCOUNT_GROUP_ACTION_PREFIX}${option.value}`,
        label: option.label,
        disabled,
      })),
    )

    return [{
      key: 'bind_group_menu',
      label: '绑定分组',
      disabled: disabled || children.length === 0,
      children,
    }]
  })

  const accountEntryItems = computed<ActionMenuItem[]>(() => actionMenuGroups(
    [
      { key: 'create', label: '手动添加账号' },
    ],
    [
      { key: 'batch_login', label: '协议登录' },
      ...ACCOUNT_IMPORT_MODES.map(({ value, label }) => ({ key: value, label })),
    ],
  ))

  const batchMenuItems = computed<AccountActionMenuItem[]>(() => actionMenuGroups<AccountActionMenuItem>(
    [
      { key: 'export', label: '导出选中账号资料' },
      { key: 'refresh', label: '批量刷新账号信息' },
    ],
    [
      { key: 'claim', label: '批量标记已领取' },
      { key: 'unclaim', label: '批量撤销已领取' },
    ],
    bindAccountGroupBatchItems.value,
    [
      { key: 'enable', label: '批量启用' },
      { key: 'disable', label: '批量禁用' },
      { key: 'delete', label: '批量删除', danger: true },
    ],
  ))

  async function handleBatchAction(action: string) {
    if (action === 'export') return options.openExport()
    if (action === 'claim' || action === 'unclaim') return options.setClaimed(action === 'claim')
    if (action.startsWith(BIND_ACCOUNT_GROUP_ACTION_PREFIX)) {
      options.selectedBindGroupId.value = action.slice(BIND_ACCOUNT_GROUP_ACTION_PREFIX.length)
      await options.bindSelectedAccountsToGroup()
      return
    }
    if (isAccountBulkAction(action)) {
      await options.runBulkAction(action)
    }
  }

  function handleAccountEntryAction(key: string) {
    if (key === 'create') {
      options.openCreateModal()
      return
    }
    if (key === 'batch_login') {
      options.openBatchLogin()
      return
    }
    if (isAccountImportAction(key)) {
      options.openImportModal(key)
    }
  }

  return {
    accountEntryItems,
    batchMenuItems,
    handleBatchAction,
    handleAccountEntryAction,
  }
}
