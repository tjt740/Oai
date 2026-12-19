<template>
  <button class="ac-claim-tag" type="button" :data-claim="item.claim_status"
    :title="hint" :aria-label="claimLabels[item.claim_status] + '，' + action"
    :disabled="item.is_demo || !item.profile_id || actions.busy.value"
    @click.stop="actions.toggle(item)">
    {{ claimLabels[item.claim_status] }}
  </button>
</template>

<script setup lang="ts">
import { computed, inject } from 'vue'
import type { Account } from '@/api/accounts'
import { claimActions, claimLabels } from './accountClaims'
import { accountClaimTimeText } from './viewUtils'

const props = defineProps<{ item: Account }>()
const actions = inject(claimActions)!
const action = computed(() => props.item.claim_status === 'claimed' ? '撤销已领取' : '标记已领取')
const hint = computed(() => {
  const row = props.item
  if (row.claim_status === 'claimed') {
    const when = row.claimed_at ? new Date(row.claimed_at).toLocaleString() : ''
    return `${row.claimed_by || '管理员'} 于 ${when} 标记已领取，点击撤销`
  }
  const reason = row.claim_status === 'unclaimed' ? '暂无核验充值时间'
    : row.deferred_key && row.claim_available_at == null ? '当前订阅已失效或有效期未核实'
    : '预计可领时间 ' + accountClaimTimeText(row)
  return reason + '，点击标记已领取'
})
</script>
