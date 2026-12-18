import { provide, type InjectionKey, type Ref } from 'vue'
import { accountsApi, type Account } from '@/api/accounts'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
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
    busy: item => pending.value.has(item.id),
    async reload(item) {
      if (pending.value.has(item.id) || balanceRefresh.busy) return
      pending.value.add(item.id)
      try {
        const snapshot = await accountsApi.rowSummary(item)
        // A page change or a newer list query may have replaced this row while waiting.
        const current = accounts.value.find(row => row.id === item.id)
        if (current) {
          current.openai_api_key = snapshot.openai_api_key
          current.login_ip = snapshot.login_ip
          current.login_socks5 = snapshot.login_socks5
        }
        if (snapshot.refresh_error) toast.error(snapshot.refresh_error, '额度刷新失败，保留上次记录')
        else {
          await onUpdated()
          toast.success('该账号的 API 余额和额度已刷新')
        }
      } catch (error) {
        if (accounts.value.includes(item)) toast.error(errorMessage(error, '请稍后再试'), '读取账号记录失败')
      } finally {
        pending.value.delete(item.id)
      }
    },
  })
}
