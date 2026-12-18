<template>
  <button class="ac-icon" :disabled="disabled" :aria-busy="busy" aria-label="刷新余额"
    :title="busy ? '正在查询当前余额' : '查询该账号最新 API 余额、总额度和已用额度'"
    @click.stop="actions.reload(item)">
    <AccountIcon name="refresh" :size="14" :class="{ 'animate-spin': busy }" />
  </button>
</template>
<script setup lang="ts">
import { computed, inject } from 'vue'
import type { Account } from '@/api/accounts'
import { useBalanceRefreshStore } from '@/stores/balanceRefresh'
import AccountIcon from './AccountIcon.vue'
import { summaryActions } from './accountSummary'
const props = defineProps<{ item: Account }>()
const actions = inject(summaryActions)!
const bulk = useBalanceRefreshStore()
const busy = computed(() => actions.busy(props.item))
const disabled = computed(() => busy.value || bulk.busy || props.item.is_demo || (!props.item.email && !props.item.user_id))
</script>
