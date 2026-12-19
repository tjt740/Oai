<template>
  <article class="ac-card" :class="{ 'ac-checked': selected }">
    <div class="ac-identity">
      <input type="checkbox" class="ac-check" :checked="selected" :disabled="item.is_demo"
        :aria-label="'选择 ' + accountPrimaryText(item)" @click.stop @change="emit('toggle', item.id)" />
      <button v-if="item.email" type="button" class="ac-name ac-email" :title="'点击复制邮箱：' + item.email"
        @click.stop="emit('copy', item.email, '邮箱')">{{ item.email }}</button>
      <span v-else class="ac-name" :title="accountPrimaryText(item)">{{ accountPrimaryText(item) }}</span>
      <button class="ac-details" aria-label="查看详情" @click="emit('inspect', item)">详情</button>
    </div>
    <div class="ac-tags">
      <AccountTag :item="item" kind="type" />
      <AccountClaimTag :item="item" />
      <button class="ac-group" :title="'筛选账号组 · ' + group" @click.stop="emit('filter', item.group_id || '__ungrouped__')">
        <AccountIcon v-if="item.group_id" name="folder" :size="13"/><span class="truncate">{{ group }}</span>
      </button>
    </div>
    <div v-if="summary" class="ac-card-meta">
      <span class="truncate" :title="summary">{{ summary }}</span>
    </div>
    <AccountNetwork :item="item" compact />
    <div class="ac-api-grid">
      <AccountApiField v-for="field in API_COLUMNS" :key="field" :item="item" :field="field"
        labelled @copy="(value, label) => emit('copy', value, label)" />
    </div>
  </article>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { Account } from '@/api/accounts'
import AccountNetwork from './AccountNetwork.vue'
import AccountApiField from './AccountApiField.vue'
import { API_COLUMNS } from './accountColumns'
import AccountIcon from './AccountIcon.vue'
import AccountClaimTag from './AccountClaimTag.vue'
import AccountTag from './AccountTag.vue'
import {
  accountPrimaryText,
  statusCategory, statusReason,
} from './viewUtils'

const props = defineProps<{ item: Account; selected: boolean; group: string }>()
const emit = defineEmits<{ toggle: [id: string]; inspect: [item: Account]; filter: [id: string]; copy: [value: string, label: string] }>()
const summary = computed(() => {
  const item = props.item
  const category = statusCategory(item)
  if (category === 'abnormal' || category === 'limited') return statusReason(item)
  return ''
})
</script>
