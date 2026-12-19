<template>
  <tr :class="{ 'ac-checked': selected }">
    <td class="ac-check-cell">
      <input type="checkbox" class="ac-check" :aria-label="'选择 ' + accountPrimaryText(item)"
        :checked="selected" :disabled="item.is_demo" @change="emit('toggle', item.id)" />
    </td>
    <td v-for="column in columns" :key="column.key" :data-column-key="column.key">
      <div v-if="column.key === 'email'" class="ac-identity">
        <div class="min-w-0">
          <button v-if="item.email" type="button" class="ac-name ac-email" :title="'点击复制邮箱：' + item.email"
            @click.stop="emit('copy', item.email, '邮箱')">{{ item.email }}</button>
          <span v-else class="ac-name" :title="accountPrimaryText(item)">{{ accountPrimaryText(item) }}</span>
          <button v-if="item.user_id && item.email" class="ac-id" title="复制用户 ID"
            @click.stop="emit('copy', item.user_id, '用户 ID')">{{ item.user_id }}</button>
        </div>
        <button v-if="item.email" class="ac-icon ac-copy" aria-label="复制邮箱" title="复制邮箱"
          @click.stop="emit('copy', item.email, '邮箱')"><AccountIcon name="copy" :size="14" /></button>
      </div>
      <AccountTag v-else-if="column.key === 'status' || column.key === 'type'" :kind="column.key" :item="item" />
      <AccountClaimTag v-else-if="column.key === 'claim_status'" :item="item" />
      <button v-else-if="column.key === 'group'" class="ac-group" :title="'筛选账号组 · ' + group"
        @click.stop="emit('filter', item.group_id || '__ungrouped__')">
        <AccountIcon v-if="item.group_id" name="folder" :size="14" /><span class="truncate">{{ group }}</span>
      </button>
      <AccountNetwork v-else-if="column.key === 'login_network'" :item="item" />
      <AccountApiField v-else-if="isApiColumn(column.key)" :field="column.key" :item="item"
        :separate-expiry="column.key === 'api_key' ? hasColumn('key_expiry') : hasColumn('credit_expiry')"
        @copy="forwardCopy" />
      <button v-else-if="column.key === 'token'" class="ac-mono truncate max-w-full" title="复制 Token"
        @click.stop="emit('copy-token', item)">{{ accountTokenPreview(item) }}</button>
      <span v-else-if="column.key === 'claim_countdown' && item.claim_status === 'claimed'" class="text-muted-foreground">已领取</span>
      <button v-else-if="column.key === 'claim_countdown'" v-countdown="deadline"
        type="button" class="ac-countdown" :disabled="deadline === null"
        :title="deadline === null ? '未核验' : '点击复制剩余倒计时'"
        @click.stop="emit('copy', claimCountdown(deadline, Date.now()).text, column.label)" />
      <div v-else @click.stop>
        <AccountCopyCell :value="values[column.key]" :label="column.label"
          @copy="emit('copy', $event, column.label)" />
      </div>
    </td>
    <td class="ac-action-cell">
      <div class="ac-row-tools">
        <button class="ac-icon ac-recharge" :disabled="item.is_demo || rechargeBusy" aria-label="查询充值时间"
          :title="rechargeBusy ? '正在查询充值时间' : '查询充值时间'"
          @click.stop="emit('recharge', item)">
          <AccountIcon name="receipt" :class="{ 'animate-spin': rechargeBusy }" />
        </button>
        <button class="ac-icon ac-edit" :disabled="item.is_demo" aria-label="编辑账号" title="编辑账号"
          @click.stop="emit('edit', item)"><AccountIcon name="edit" /></button>
        <span v-if="item.openai_api_key?.has_key" class="ac-key-present">已有 Key</span>
        <span v-else-if="item.login_failed" class="ac-key-present">登录失败</span>
        <button v-else type="button" class="ac-get-key" :aria-busy="extracting"
          :disabled="item.is_demo || keyBusy || rechargeBusy"
          :title="item.openai_api_key?.has_platform_credentials ? '手动领取 API Key 并查询额度' : '检查已保存的 Platform 授权并领取 Key'"
          @click.stop="emit('extract', item)">
          <AccountIcon v-if="extracting" name="refresh" class="animate-spin" :size="13" />
          {{ extracting ? '领取中' : '领取 Key' }}
        </button>
        <button class="ac-details" title="查看详情" aria-label="查看详情"
          @click="emit('inspect', item)">详情</button>
      </div>
    </td>
  </tr>
</template>

<script setup lang="ts">
import { computed, inject } from 'vue'
import { claimCountdown } from './claimCountdown'
import { claimClockKey } from './useClaimClock'
import type { Account } from '@/api/accounts'
import AccountNetwork from './AccountNetwork.vue'
import AccountCopyCell from './AccountCopyCell.vue'
import AccountIcon from './AccountIcon.vue'
import AccountClaimTag from './AccountClaimTag.vue'
import AccountTag from './AccountTag.vue'
import AccountApiField from './AccountApiField.vue'
import { isApiColumn, type AccountColumnDefinition, type AccountColumnKey } from './accountColumns'
import {
  accountCreatedText, accountPrimaryText, accountTokenPreview,
  accountClaimTimestamp, accountClaimTimeText, accountRechargeTimeText,
  openAIAPIKeyCreditExpiryText, openAIAPIKeyExpiryText,
} from './viewUtils'

const props = defineProps<{
  item: Account
  group: string
  columns: AccountColumnDefinition[]
  selected: boolean
  extracting: boolean
  keyBusy: boolean
  rechargeBusy?: boolean
}>()
const emit = defineEmits<{
  toggle: [id: string]
  inspect: [item: Account]
  edit: [item: Account]
  extract: [item: Account]
  recharge: [item: Account]
  filter: [id: string]
  copy: [value: string, label: string]
  'copy-token': [item: Account]
}>()

const vCountdown = inject(claimClockKey)!
const deadline = computed(() => accountClaimTimestamp(props.item))

function hasColumn(key: AccountColumnKey) {
  return props.columns.some(column => column.key === key)
}
function forwardCopy(value: string, label: string) {
  emit('copy', value, label)
}
const values = computed(() => ({
  key_expiry: openAIAPIKeyExpiryText(props.item),
  credit_expiry: openAIAPIKeyCreditExpiryText(props.item),
  created_at: accountCreatedText(props.item),
  recharge_time: accountRechargeTimeText(props.item),
  claim_available_at: accountClaimTimeText(props.item),
}))
</script>
