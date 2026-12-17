<template>
  <button
    type="button"
    class="block max-w-full rounded text-left transition-colors hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-default disabled:opacity-60"
    :class="mono ? 'font-mono text-xs' : 'text-sm'"
    :disabled="!copyValue"
    :title="copyValue ? `点击复制${label}` : `${label}为空`"
    @click="emit('copy', copyValue, label)"
  >
    <span class="block max-w-full" :class="full ? 'whitespace-normal break-all' : 'truncate'">{{ displayValue }}</span>
  </button>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  value: unknown
  label: string
  copyText?: string
  mono?: boolean
  full?: boolean
}>(), {
  copyText: '',
  mono: false,
  full: false,
})

const displayValue = computed(() => String(props.value ?? '').trim() || '-')
const copyValue = computed(() => {
  const display = displayValue.value
  const value = String(props.copyText || '').trim() || display
  return ['-', '未提取', '未读取', '未核验'].includes(display) ? '' : value
})

const emit = defineEmits<{
  (e: 'copy', value: string, label: string): void
}>()
</script>
