<template>
  <button v-if="!inline" type="button" class="ac-icon" :data-mode="mode"
    :disabled="disabled" :aria-busy="busy" aria-label="刷新余额"
    :title="hint" @click.stop="actions.reload(item)">
    <AccountIcon name="refresh" :size="14" :class="{ 'animate-spin': busy }" />
  </button>
  <span v-else class="ac-balance-notice" :data-mode="mode" :aria-busy="busy">
    <span class="ac-balance-message">
      <span class="ac-balance-title">
        <AccountIcon v-if="busy" name="refresh" :size="14" class="animate-spin" />
        {{ notice.title }}
      </span>
      <small v-if="notice.at" :title="timeHint">{{ shortTime }}</small>
      <small v-else-if="notice.reason">{{ notice.reason }}</small>
    </span>
    <button v-if="notice.action" type="button" class="ac-query" :disabled="disabled" :title="hint"
      @click.stop="actions.reload(item)">{{ notice.action }}</button>
  </span>
</template>

<script setup lang="ts">
import { computed, inject } from 'vue'
import type { Account } from '@/api/accounts'
import { useBalanceRefreshStore } from '@/stores/balanceRefresh'
import AccountIcon from './AccountIcon.vue'
import { summaryActions } from './accountSummary'
import { balanceAction, balanceNotice } from './balanceAction'
import { formatAccountDate } from './viewUtils'

const props = defineProps<{ item: Account; inline?: boolean }>()
const actions = inject(summaryActions)!
const bulk = useBalanceRefreshStore()
const mode = computed(() => balanceAction(props.item, actions.busy(props.item)))
const busy = computed(() => mode.value === 'checking')
const notice = computed(() => balanceNotice(props.item, mode.value))
const timeText = computed(() => formatAccountDate(notice.value.at))
const shortTime = computed(() => timeText.value.slice(5).replace('-', '/'))
const timeHint = computed(() => '预计自动查询余额 ' + timeText.value)
const disabled = computed(() => mode.value === 'locked' || busy.value || bulk.busy || props.item.is_demo
  || (!props.item.email && !props.item.user_id && !props.item.access_token))
const hint = computed(() => {
  if (mode.value === 'locked') return props.item.login_failed ? '登录失败，无法查询余额' : '缺少 Platform 授权，无法查询余额'
  if (busy.value) return '正在查询当前余额'
  if (bulk.busy) return '批量余额查询进行中'
  return '查询该账号的 API 余额、总额度和本月用量，不创建 Key'
})
</script>

<style scoped>
.ac-balance-notice {
  display: inline-flex; align-items: center; justify-content: space-between;
  gap: 4px; width: min(100%, 136px); text-align: left; font-size: 13px; line-height: 18px;
  color: var(--hint); font-variant-numeric: tabular-nums;
}
.ac-balance-message { display: grid; gap: 2px; min-width: 0; }
.ac-balance-message small { color: var(--hint); font-size: 12px; line-height: 16px; }
.ac-balance-title { display: flex; align-items: center; gap: 5px; }
.ac-balance-notice[data-mode="query"] .ac-balance-title { color: var(--limited); }
.ac-balance-notice[data-mode="retry"] .ac-balance-title { color: var(--abnormal); }
.ac-balance-notice[data-mode="checking"] .ac-balance-title { color: var(--accent); }
.ac-balance-notice .ac-query {
  flex: none; color: var(--accent); font-weight: 500; padding: 0 5px; min-height: 34px; border-radius: 6px;
}
.ac-query:hover:enabled { background: var(--selected); }
.ac-card .ac-balance-notice, .ac-split-credit .ac-balance-notice { font-size: 12px; }
.ac-card .ac-balance-message small, .ac-split-credit .ac-balance-message small { font-size: 11px; }
.ac-split-credit .ac-balance-notice { flex-wrap: wrap; }
@media (pointer: coarse) { .ac-query { min-height: 40px; } }
</style>
