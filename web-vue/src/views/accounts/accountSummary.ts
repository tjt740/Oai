import { provide, type InjectionKey, type Ref } from 'vue'
import { accountsApi, type Account } from '@/api/accounts'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { hideLinks } from '@/lib/proxyDisplay'
import { hasBalance } from './balanceAction'
import { useBalanceRefreshStore } from '@/stores/balanceRefresh'
import { storeToRefs } from 'pinia'

export const summaryActions: InjectionKey<{
  busy: (item: Account) => boolean
  reload: (item: Account) => Promise<void>
}> = Symbol('account-summary')

export function provideAccountSummary(accounts: Ref<Account[]>, onUpdated: () => Promise<void>) {
  const balanceRefresh = useBalanceRefreshStore()
  const { rows: pending } = storeToRefs(balanceRefresh)
  const toast = useToast()
  provide(summaryActions, {
    busy: item => pending.value.has(item.profile_id || item.id),
    async reload(item) {
      const id = item.profile_id || item.id
      if (pending.value.has(id) || balanceRefresh.busy || item.login_failed || !item.openai_api_key?.has_platform_credentials) return
      const findCurrent = () => accounts.value.find(row => (row.profile_id || row.id) === id)
      pending.value.add(id)
      try {
        const snapshot = await accountsApi.rowSummary(item)
        // A page change or a newer list query may have replaced this row while waiting.
        const current = findCurrent()
        const failure = hideLinks(snapshot.refresh_error || '')
        if (current) {
          current.openai_api_key = failure
            ? { ...snapshot.openai_api_key, last_error: failure }
            : snapshot.openai_api_key
          current.login_ip = snapshot.login_ip
          current.login_socks5 = snapshot.login_socks5
        }
        if (failure) toast.error(failure, current && hasBalance(current) ? '额度刷新异常，已保留余额' : '余额查询失败')
        else {
          await onUpdated()
          toast.success('该账号的 API 余额和额度已刷新')
        }
      } catch (error) {
        const current = findCurrent()
        if (current?.openai_api_key) {
          const reason = hideLinks(errorMessage(error, '请稍后再试'))
          current.openai_api_key.last_error = reason
          toast.error(reason, '余额查询失败')
        }
      } finally {
        pending.value.delete(id)
      }
    },
  })
}
