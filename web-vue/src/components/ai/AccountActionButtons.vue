<template>
  <div class="flex items-center gap-2" :class="alignClass">
    <Button
      size="xs"
      variant="outline"
      root-class="w-14 justify-center"
      :disabled="item.is_demo"
      @click="emit('edit')"
    >
      编辑
    </Button>
    <FloatingActionMenu
      label="更多操作"
      :items="menuItems"
      :disabled="item.is_demo"
      align="right"
      size="sm"
      trigger-class="h-7 justify-center px-2 text-[11px]"
      :trigger-width="80"
      @select="handleSelect"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button } from 'nanocat-ui'
import type { ActionMenuItem } from 'nanocat-ui'
import type { Account } from '@/api/accounts'
import FloatingActionMenu from './FloatingActionMenu.vue'

const props = withDefaults(defineProps<{
  item: Account
  extractingApiKey?: boolean
  updatingApiKeyAuto?: boolean
  queryingRecharge?: boolean
  align?: 'start' | 'end'
}>(), {
  extractingApiKey: false,
  updatingApiKeyAuto: false,
  queryingRecharge: false,
  align: 'start',
})

const emit = defineEmits<{
  (e: 'edit'): void
  (e: 'extract-api-key'): void
  (e: 'toggle-api-key-auto'): void
  (e: 'query-recharge'): void
}>()

const alignClass = computed(() => (
  props.align === 'end' ? 'justify-end' : 'justify-start'
))

const actionBusy = computed(() => props.extractingApiKey || props.updatingApiKeyAuto || props.queryingRecharge)

const menuItems = computed<ActionMenuItem[]>(() => [
  {
    key: 'query-recharge',
    label: props.queryingRecharge ? '正在查询...' : '查询充值时间',
    disabled: actionBusy.value,
  },
  {
    key: 'extract-api-key',
    label: props.extractingApiKey
      ? '正在处理...'
      : props.item.openai_api_key?.has_key
        ? '刷新余额和有效期'
        : props.item.openai_api_key?.has_platform_credentials ? '提取 API Key' : '无头登录并提取 Key',
    disabled: actionBusy.value,
  },
  ...(props.item.deferred_key ? [{
    key: 'toggle-api-key-auto',
    label: props.updatingApiKeyAuto
      ? '正在设置...'
      : props.item.openai_api_key?.auto_extract
        ? '关闭自动提取 Key'
        : props.item.openai_api_key?.has_platform_credentials ? '开启自动提取 Key' : '无头登录并开启自动提取',
    disabled: actionBusy.value,
  }] : []),
])

function handleSelect(key: string) {
  if (key === 'query-recharge') emit('query-recharge')
  if (key === 'extract-api-key') emit('extract-api-key')
  if (key === 'toggle-api-key-auto') emit('toggle-api-key-auto')
}
</script>
