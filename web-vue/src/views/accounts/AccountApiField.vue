<template>
  <div class="ac-api-field" :data-field="field">
    <span v-if="labelled" class="ac-api-label">{{ ACCOUNT_COLUMN_MAP[field].label }}</span>
    <AccountKeyTools v-if="field === 'api_key'" :item="item" @copy="(value, label) => emit('copy', value, label)" />
    <template v-else>
      <span v-if="amount === '未读取' || amount === '未知'" class="ac-unknown">{{ amount }}</span>
      <AccountCopyCell v-else :value="amount" :label="ACCOUNT_COLUMN_MAP[field].label" full
        :class="field === 'api_balance' ? 'ac-balance' : 'ac-granted'"
        @click.stop @copy="emit('copy', $event, ACCOUNT_COLUMN_MAP[field].label)" />
    </template>
    <span v-if="secondary" class="ac-api-secondary" :title="secondary"
      :class="{ 'ac-used': field === 'api_quota' && item.openai_api_key?.total_used != null }">{{ secondaryLabel }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { Account } from '@/api/accounts'
import { ACCOUNT_COLUMN_MAP, type ApiColumnKey } from './accountColumns'
import AccountKeyTools from './AccountKeyTools.vue'
import AccountCopyCell from './AccountCopyCell.vue'
import {
  openAIAPIKeyBalanceText, openAIAPIKeyCreditExpiryText,
  openAIAPIKeyExpiryText,
} from './viewUtils'

const props = defineProps<{ item: Account; field: ApiColumnKey; labelled?: boolean; separateExpiry?: boolean }>()
const emit = defineEmits<{ copy: [value: string, label: string] }>()
const amount = computed(() => {
  return openAIAPIKeyBalanceText(props.item, props.field === 'api_quota' ? 'total_granted' : 'balance')
})
const secondary = computed(() => {
  const { item, field } = props
  if (field === 'api_quota') {
    if (item.openai_api_key?.total_used == null && item.openai_api_key?.total_granted == null) return ''
    return '已用 ' + openAIAPIKeyBalanceText(item, 'total_used')
  }
  if (props.separateExpiry) return ''
  const expiry = field === 'api_key' ? openAIAPIKeyExpiryText(item) : openAIAPIKeyCreditExpiryText(item)
  if (expiry === '-' || (field === 'api_key' && expiry === '永不过期')) return ''
  return /^\d{4}-/.test(expiry) ? `${expiry} 到期` : expiry
})
const secondaryLabel = computed(() => secondary.value.replace(/ \d{2}:\d{2} 到期$/, ' 到期'))
</script>
