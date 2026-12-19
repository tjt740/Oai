<template>
  <section ref="panel" class="ac-detail" aria-label="账号详情" tabindex="-1" @keydown.esc="closeDetail">
    <div class="ac-detail-nav">
      <strong>账号详情</strong>
      <div class="flex items-center gap-1">
        <span class="mr-2 tabular-nums">本页 {{ index + 1 }} / {{ count }}</span>
        <button class="ac-icon" aria-label="上一个账号" :disabled="!index" @click="emit('step', -1)">
          <AccountIcon name="previous" />
        </button>
        <button class="ac-icon" aria-label="下一个账号" :disabled="index === count - 1" @click="emit('step', 1)">
          <AccountIcon name="next" />
        </button>
        <button v-if="closable" class="ac-icon" aria-label="关闭详情" @click="emit('close')">
          <AccountIcon name="close" />
        </button>
      </div>
    </div>
    <div class="ac-detail-body">
      <div class="ac-profile">
        <div class="ac-identity">
          <AccountAvatar :text="accountPrimaryText(item)" />
          <div class="min-w-0">
            <button class="ac-detail-name" :title="item.email ? '复制邮箱' : '复制账号'"
              @click="emit('copy', accountPrimaryText(item), item.email ? '邮箱' : '账号')">
              {{ accountPrimaryText(item) }} <AccountIcon name="copy" :size="14" />
            </button>
            <div class="ac-tags">
              <button title="复制状态" @click="emit('copy', statusText(item), '状态')">
                <AccountTag :item="item" kind="status" />
              </button>
              <button title="复制套餐" @click="emit('copy', accountTypeText(item), '套餐')">
                <AccountTag :item="item" kind="type" />
              </button>
              <AccountClaimTag :item="item" />
              <span class="truncate">{{ group }}</span>
            </div>
          </div>
        </div>
        <AccountActionButtons :item="item" :extracting-api-key="extracting" :updating-api-key-auto="updating"
          :querying-recharge="recharging" @edit="emit('edit', item)" @extract-api-key="emit('extract', item)"
          @toggle-api-key-auto="emit('auto', item)" @query-recharge="emit('recharge', item)" />
      </div>

      <div v-if="statusCategory(item) !== 'normal' || item.status_reason || statusRawError(item)"
        class="ac-note" :data-tone="statusCategory(item)">
        {{ statusReason(item) }}
        <details v-if="statusRawError(item)"><summary>原始报错</summary>{{ statusRawError(item) }}</details>
      </div>

      <div class="ac-key-block">
        <div class="flex items-center justify-between gap-2">
          <strong class="flex items-center gap-1">API 余额 <BalanceRefreshButton v-if="hasBalance(item)" :item="item" /></strong>
          <span v-if="hasBalance(item)" class="ac-amount ac-balance">{{ openAIAPIKeyBalanceText(item) }}</span>
          <BalanceRefreshButton v-else :item="item" inline />
        </div>
        <dl class="ac-fields">
          <div>
            <dt>API Key</dt>
            <dd>
              <AccountKeyTools :key="item.id" :item="item" @copy="(value, label) => emit('copy', value, label)" />
            </dd>
          </div>
          <div><dt>Key 有效期</dt><dd>{{ openAIAPIKeyExpiryText(item) }}</dd></div>
          <div v-if="item.openai_api_key?.credit_expires_at"><dt>余额有效期</dt><dd>{{ openAIAPIKeyCreditExpiryText(item) }}</dd></div>
          <div><dt>API 总额度</dt><dd :class="{ 'ac-granted': item.openai_api_key?.total_granted != null }">{{ openAIAPIKeyBalanceText(item, 'total_granted') }}</dd></div>
          <div><dt>本月 API 用量</dt><dd :class="{ 'ac-used': item.openai_api_key?.total_used != null }">{{ openAIAPIKeyBalanceText(item, 'total_used') }}</dd></div>
          <div v-if="item.openai_api_key?.credit_benefit"><dt>订阅赠送额度</dt><dd>{{ item.openai_api_key?.credit_benefit.received ? '已到账' : item.openai_api_key?.credit_benefit.status === 'active' ? '已关联，待到账' : item.openai_api_key?.credit_benefit.status === 'ineligible' ? '暂不符合领取条件' : '等待领取确认' }}</dd></div>
          <div v-if="item.deferred_key"><dt>自动提取</dt><dd>{{ item.openai_api_key?.auto_extract ? '订阅满 7 天后复核' : '已关闭' }}</dd></div>
          <div v-else><dt>自动查询</dt><dd>倒计时结束后只查额度</dd></div>
          <div v-if="item.deferred_key || item.recharge_info?.subscription_active != null"><dt>订阅状态</dt><dd>{{ subscriptionValidityText(item.recharge_info) }}</dd></div>
        </dl>
        <p v-if="!item.login_failed && !item.openai_api_key?.has_platform_credentials && item.openai_api_key?.platform_error"
          class="ac-note" data-tone="abnormal">{{ platformAuthorizationMessage(item.openai_api_key.platform_error) }}</p>
        <p v-else-if="item.openai_api_key?.last_error" class="ac-note" data-tone="abnormal">{{ item.openai_api_key.last_error }}</p>
      </div>

      <dl class="ac-fields">
        <div v-for="field in fields" :key="field.label">
          <dt>{{ field.label }}</dt>
          <dd>
            <AccountCopyCell :value="field.value" :label="field.label" :mono="field.mono"
              full @copy="emit('copy', $event, field.label)" />
            <IpCountry v-if="field.ip" :ip="field.ip" />
          </dd>
        </div>
        <div>
          <dt>Token</dt>
          <dd>
            <button class="ac-mono" :disabled="!item.cookie && !item.access_token"
              title="复制 Token" @click="emit('copy-token', item)">{{ accountTokenPreview(item) }}</button>
          </dd>
        </div>
      </dl>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { Account } from '@/api/accounts'
import { parseProxyReference } from '@/api/proxy'
import AccountActionButtons from '@/components/ai/AccountActionButtons.vue'
import { platformAuthorizationMessage } from './keyAuthorization'
import AccountAvatar from './AccountAvatar.vue'
import AccountKeyTools from './AccountKeyTools.vue'
import BalanceRefreshButton from './BalanceRefreshButton.vue'
import { hasBalance } from './balanceAction'
import AccountCopyCell from './AccountCopyCell.vue'
import IpCountry from './IpCountry.vue'
import AccountIcon from './AccountIcon.vue'
import AccountClaimTag from './AccountClaimTag.vue'
import AccountTag from './AccountTag.vue'
import {
  accountCreatedText, accountPrimaryText, accountProxyText,
  accountTokenPreview, accountTypeText, statusText, openAIAPIKeyBalanceText, openAIAPIKeyCreditExpiryText,
  openAIAPIKeyExpiryText, subscriptionValidityText, statusCategory, statusRawError, statusReason,
} from './viewUtils'

const props = defineProps<{
  item: Account
  group: string
  index: number
  count: number
  closable: boolean
  extracting: boolean
  updating: boolean
  recharging?: boolean
}>()
const emit = defineEmits<{
  step: [offset: number]
  close: []
  edit: [item: Account]
  extract: [item: Account]
  auto: [item: Account]
  recharge: [item: Account]
  copy: [value: string, label: string]
  'copy-token': [item: Account]
}>()
const panel = ref<HTMLElement>()
let previousFocus: HTMLElement | null = null
onMounted(() => {
  if (!props.closable) return
  previousFocus = document.activeElement as HTMLElement | null
  panel.value?.focus({ preventScroll: true })
})
onBeforeUnmount(() => previousFocus?.focus({ preventScroll: true }))
function closeDetail() {
  if (props.closable && !panel.value?.querySelector('[aria-expanded="true"]')) emit('close')
}

const fields = computed(() => {
  const item = props.item
  return [
    { label: '用户 ID', value: item.user_id, mono: true },
    { label: '创建时间', value: accountCreatedText(item) },
    { label: '登录出口 IP', value: item.login_ip || '未记录', ip: item.login_ip },
    { label: '登录 SOCKS5', value: item.login_socks5 || '未记录' },
    { label: '当前代理', value: parseProxyReference(item.proxy).mode === 'custom' ? '自定义代理' : accountProxyText(item) },
  ]
})
</script>
