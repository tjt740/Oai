<template>
  <FloatingActionMenu :label="pending ? '复制中…' : '管理'" :items="menu" @select="select" />
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ActionMenuItem } from 'nanocat-ui'
import { accountsApi, type Account, type AccountKeyLabel, type AccountListParams } from '@/api/accounts'
import { useToast } from '@/composables/useToast'
import FloatingActionMenu from '@/components/ai/FloatingActionMenu.vue'

const props = defineProps<{ items: ActionMenuItem[]; selected: Account[]; filters: AccountListParams; copyDisabled: boolean }>()
const emit = defineEmits<{ select: [key: string] }>()
const scope = computed(() => props.selected.length ? '选中账号' : '全部筛选结果')
const pending = ref('')
const copyDisabled = computed(() => props.copyDisabled || !!pending.value)
const menu = computed(() => [
  ...props.items,
  { key: 'scope', label: props.selected.length ? `已选 ${props.selected.length} 个账号` : scope.value, heading: true, dividerBefore: true },
  { key: 'copy_key', label: '复制 Key', disabled: copyDisabled.value },
  { key: 'copy_line', label: '复制账号 · Key · 余额', disabled: copyDisabled.value },
])
const toast = useToast()

function select(key: string) {
  if (key === 'copy_key' || key === 'copy_line') void copy(key === 'copy_key' ? 'key' : 'line')
  else emit('select', key)
}

function formatRow(row: AccountKeyLabel, withAmount: boolean) {
  const key = row.api_key?.trim()
  if (!key || !key.startsWith('sk-') || /\s/.test(key)) return ''
  if (!withAmount) return key
  const currency = /^[A-Z]{3}$/.test(row.currency || '') ? row.currency : 'USD'
  const amount = row.balance != null && Number.isFinite(row.balance) ? currency + ' ' + row.balance.toFixed(2) : '未读取'
  return [(row.email || '无邮箱').replace(/[\r\n\t]/g, ''), key, amount].join('----')
}

async function copy(kind: 'key' | 'line') {
  if (copyDisabled.value) return
  pending.value = kind
  const from = scope.value
  try {
    const rows = props.selected.length
      ? props.selected.map(({ email, openai_api_key: key }) => ({
          email, api_key: key?.api_key, balance: key?.balance, currency: key?.currency,
        }))
      : (await accountsApi.keyLabels(props.filters)).items
    const lines = rows.map(row => formatRow(row, kind === 'line')).filter(Boolean)
    if (!lines.length) return toast.warning('没有可以复制的Key')
    await navigator.clipboard.writeText(lines.join('\n'))
    toast.success(from + '已复制 ' + lines.length + ' 条记录')
  } catch {
    toast.error('读取或复制失败，请检查剪贴板权限后重试')
  } finally {
    pending.value = ''
  }
}
</script>
