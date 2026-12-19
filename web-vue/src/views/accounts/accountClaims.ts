import { provide, ref, type InjectionKey, type Ref } from 'vue'
import { accountsApi, type Account, type ClaimStatus } from '@/api/accounts'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'

export const claimLabels: Record<ClaimStatus, string> = {
  claimed: '已领取',
  unclaimed: '未领取',
  available: '可领取',
  unavailable: '不可领取',
}

export const claimOptions = [
  { value: 'all', label: '领取状态' },
  ...Object.entries(claimLabels).map(([value, label]) => ({ value, label })),
]

export const claimActions: InjectionKey<{
  busy: Ref<boolean>
  toggle: (row: Account) => void
}> = Symbol('account-claims')

export function provideClaimActions(reload: () => Promise<void>, clearSelection: () => void) {
  const busy = ref(false)
  const toast = useToast()
  const dialog = useConfirmDialog()

  async function update(rows: Account[], claimed: boolean, batch = false) {
    if (!rows.length || busy.value) return
    const ids = rows.map(row => row.profile_id)
    if (ids.some(id => !id)) {
      toast.error('账号信息不完整，请刷新列表后重试')
      return
    }
    const target = batch ? `选中的 ${rows.length} 个账号` : rows[0].email || rows[0].id
    const confirmed = await dialog.ask({
      title: claimed ? '标记已领取' : '撤销已领取',
      message: claimed
        ? `将${target}标记为已领取？此操作仅更新本系统的记录。`
        : `撤销${target}的领取标记？系统会重新按核验的充值时间判断，满 7 天显示可领取，未满显示不可领取，无核验时间显示未领取。`,
      confirmText: claimed ? '标记已领取' : '撤销标记',
    })
    if (!confirmed) return
    busy.value = true
    try {
      const { updated } = await accountsApi.setClaimed(ids, claimed)
      if (batch) clearSelection()
      await reload()
      toast.success(updated ? `已更新 ${updated} 个账号的领取状态` : '领取状态无需更改')
    } catch (error) {
      toast.error(errorMessage(error, '请刷新后重试'), '领取状态更新失败')
      if ((error as { status?: number }).status === 409) await reload()
    } finally {
      busy.value = false
    }
  }
  provide(claimActions, {
    busy,
    toggle: row => void update([row], row.claim_status !== 'claimed'),
  })
  return { claimBusy: busy, setBatchClaimed: (rows: Account[], claimed: boolean) => update(rows, claimed, true) }
}
