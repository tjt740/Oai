<template>
  <span v-if="kind === 'status'" class="ac-status" :data-tone="statusCategory(item)" :title="statusReason(item)">
    <i class="ac-dot" />{{ statusText(item) }}
  </span>
  <span v-else class="ac-plan" :data-plan="accountPlanKind(item)" :title="accountTypeText(item)">
    {{ accountTypeText(item) }}
  </span>
</template>

<script setup lang="ts">
import type { Account } from '@/api/accounts'
import { accountPlanKind, accountTypeText, statusCategory, statusReason, statusText } from './viewUtils'

defineProps<{ item: Account; kind: 'status' | 'type' }>()
</script>
