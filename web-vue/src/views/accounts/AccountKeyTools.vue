<template>
  <div class="ac-key-line" @click.stop>
    <AccountCopyCell v-if="summary?.has_key && summary.api_key"
      :value="openAIAPIKeyPreviewText(item)" :copy-text="openAIAPIKeyText(item)" label="API Key"
      mono @copy="emit('copy', $event, 'API Key')" />
    <span v-else :class="summary?.has_key ? 'ac-mono' : 'ac-unknown'">{{ openAIAPIKeyPreviewText(item) }}</span>
    <div class="ac-key-actions">
      <button class="ac-icon" aria-label="复制完整 Key" title="复制完整 Key" :disabled="!summary?.api_key"
        @click="emit('copy', summary?.api_key || '', 'API Key')"><AccountIcon name="copy" :size="14" /></button>
      <button class="ac-icon" :class="{ 'ac-key-error': summary?.last_error }" aria-label="查看 Key 详情"
        title="查看完整 Key、额度和最近检查时间" @click="showPanel"><AccountIcon name="eye" :size="15" /></button>
      <BalanceRefreshButton :item="item" />
    </div>
    <dialog v-if="open" ref="panel" @close="open = false" class="ac-surface ac-picker ac-key-panel" aria-label="API Key 详情"
      @click.self="panel?.close()" @keydown.esc.stop>
      <div class="ac-detail-nav">
        <strong>API Key 详情</strong>
        <button class="ac-icon" aria-label="关闭 Key 详情" @click="panel?.close()"><AccountIcon name="close" /></button>
      </div>
      <div class="ac-key-content">
        <strong>{{ accountPrimaryText(item) }}</strong>
        <dl class="ac-fields">
          <div class="ac-full-key"><dt>完整 API Key</dt><dd>
            <AccountCopyCell v-if="summary?.api_key" :value="summary.api_key" label="API Key" mono full
              @copy="emit('copy', $event, 'API Key')" />
            <span v-else>{{ summary?.has_key ? '未保存完整 Key' : openAIAPIKeyPreviewText(item) }}</span>
          </dd></div>
          <div><dt>Key 有效期</dt><dd>{{ openAIAPIKeyExpiryText(item) }}</dd></div>
          <div><dt>API 余额</dt>
            <dd v-if="hasBalance(item)" class="ac-balance">{{ openAIAPIKeyBalanceText(item) }}</dd>
            <dd v-else><BalanceRefreshButton :item="item" inline /></dd>
          </div>
          <div v-if="summary?.credit_expires_at"><dt>余额有效期</dt><dd>{{ openAIAPIKeyCreditExpiryText(item) }}</dd></div>
          <div><dt>API 总额度</dt><dd :class="{ 'ac-granted': summary?.total_granted != null }">{{ openAIAPIKeyBalanceText(item, 'total_granted') }}</dd></div>
          <div><dt>本月 API 用量</dt><dd :class="{ 'ac-used': summary?.total_used != null }">{{ openAIAPIKeyBalanceText(item, 'total_used') }}</dd></div>
          <div v-if="summary?.credit_benefit"><dt>订阅赠送额度</dt><dd>{{ summary?.credit_benefit.received ? '已到账' : summary?.credit_benefit.status === 'active' ? '已关联，待到账' : summary?.credit_benefit.status === 'ineligible' ? '暂不符合领取条件' : '等待领取确认' }}</dd></div>
          <div><dt>上次检查</dt><dd>{{ checkedAt }}</dd></div>
        </dl>
        <p v-if="summary?.last_error" class="ac-note" data-tone="abnormal">{{ summary.last_error }}</p>
      </div>
    </dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import type { Account } from '@/api/accounts'
import AccountCopyCell from './AccountCopyCell.vue'
import AccountIcon from './AccountIcon.vue'
import BalanceRefreshButton from './BalanceRefreshButton.vue'
import { hasBalance } from './balanceAction'
import {
  accountPrimaryText, formatAccountDate, openAIAPIKeyBalanceText,
  openAIAPIKeyCreditExpiryText, openAIAPIKeyExpiryText, openAIAPIKeyPreviewText, openAIAPIKeyText,
} from './viewUtils'

const props = defineProps<{ item: Account }>()
const emit = defineEmits<{ copy: [value: string, label: string] }>()
const panel = ref<HTMLDialogElement>()
const open = ref(false)
async function showPanel() {
  open.value = true
  await nextTick()
  panel.value?.showModal()
}
const summary = computed(() => props.item.openai_api_key)
const checkedAt = computed(() => formatAccountDate(Date.parse(summary.value?.last_checked_at || '') / 1000))
</script>
