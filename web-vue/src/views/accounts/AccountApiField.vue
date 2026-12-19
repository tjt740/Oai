<template>
  <div class="ac-api-field" :data-field="field">
    <span v-if="labelled" class="ac-api-label">{{ ACCOUNT_COLUMN_MAP[field].label }}</span>
    <AccountKeyTools v-if="field === 'api_key'" :item="item" @copy="(value, label) => emit('copy', value, label)" />
    <BalanceRefreshButton v-else-if="missingBalance" :item="item" inline />
    <div v-else class="flex items-center gap-1">
      <span v-if="amount === '未读取' || amount === '未知'" class="ac-unknown">{{ amount }}</span>
      <AccountCopyCell v-else :value="amount" :label="ACCOUNT_COLUMN_MAP[field].label" full
        :class="field === 'api_balance' ? 'ac-balance' : 'ac-granted'"
        @click.stop @copy="emit('copy', $event, ACCOUNT_COLUMN_MAP[field].label)" />
      <BalanceRefreshButton v-if="field === 'api_balance'" :item="item" />
    </div>
    <span v-if="field === 'api_balance' && !missingBalance && item.openai_api_key?.last_error" class="ac-api-secondary balance-error"
      :title="'刷新失败，保留上次成功记录 · ' + item.openai_api_key.last_error">刷新失败</span>
    <span v-if="field === 'api_balance' && !missingBalance && checkedAt" class="ac-api-secondary balance-update" :title="'最近成功查询 ' + checkedAt">{{ checkedLabel }} 已查询</span>
    <span v-if="secondary" class="ac-api-secondary" :title="secondary"
      :class="{ 'ac-used': field === 'api_quota' && item.openai_api_key?.total_used != null }">{{ secondaryLabel }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { Account } from '@/api/accounts'
import { ACCOUNT_COLUMN_MAP, type ApiColumnKey } from './accountColumns'
import AccountKeyTools from './AccountKeyTools.vue'
import BalanceRefreshButton from './BalanceRefreshButton.vue'
import { hasBalance } from './balanceAction'
import AccountCopyCell from './AccountCopyCell.vue'
import {
  openAIAPIKeyBalanceText, openAIAPIKeyCreditExpiryText,
  openAIAPIKeyExpiryText, formatAccountDate,
} from './viewUtils'

const props = defineProps<{ item: Account; field: ApiColumnKey; labelled?: boolean; separateExpiry?: boolean }>()
const emit = defineEmits<{ copy: [value: string, label: string] }>()
const missingBalance = computed(() => props.field === 'api_balance' && !hasBalance(props.item))
const checkedAt = computed(() => {
  const stamp = props.item.openai_api_key?.last_checked_at
  const value = stamp && formatAccountDate(Date.parse(stamp) / 1000)
  return value && value !== '-' ? value : ''
})
const checkedLabel = computed(() => {
  const today = formatAccountDate(Date.now() / 1000).slice(0, 10)
  return checkedAt.value.startsWith(today) ? checkedAt.value.slice(11) : checkedAt.value.slice(5).replace('-', '/')
})
const amount = computed(() => {
  return openAIAPIKeyBalanceText(props.item, props.field === 'api_quota' ? 'total_granted' : 'balance')
})
const secondary = computed(() => {
  const { item, field } = props
  if (field === 'api_quota') {
    if (item.openai_api_key?.total_used == null && item.openai_api_key?.total_granted == null) return ''
    return '本月已用 ' + openAIAPIKeyBalanceText(item, 'total_used')
  }
  if (props.separateExpiry) return ''
  const expiry = field === 'api_key' ? openAIAPIKeyExpiryText(item) : openAIAPIKeyCreditExpiryText(item)
  if (expiry === '-' || (field === 'api_key' && expiry === '永不过期')) return ''
  return /^\d{4}-/.test(expiry) ? `${expiry} 到期` : expiry
})
const secondaryLabel = computed(() => secondary.value.replace(/ \d{2}:\d{2} 到期$/, ' 到期'))
</script>

<style scoped>
.balance-update{font-size:11px;white-space:nowrap}
.balance-error{color:var(--abnormal)}
</style>
