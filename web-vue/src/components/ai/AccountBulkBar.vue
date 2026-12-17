<template>
  <div class="ac-bulk" role="group" :aria-label="`本页已选 ${selectedCount} 个账号`">
    <FloatingActionMenu
      :label="busy && busyLabel ? busyLabel : `批量操作 (${selectedCount})`"
      :items="items"
      :disabled="busy"
      align="right"
      @select="emit('select', $event)"
    />
    <button type="button" aria-label="取消选择" title="取消选择" :disabled="busy" @click="emit('clear')">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
        <path d="M6 6l12 12M6 18L18 6" />
      </svg>
    </button>
  </div>
</template>

<script setup lang="ts">
import type { ActionMenuItem } from 'nanocat-ui'
import FloatingActionMenu from './FloatingActionMenu.vue'

type BulkActionMenuItem = ActionMenuItem & {
  children?: BulkActionMenuItem[]
}

defineProps<{
  selectedCount: number
  busy: boolean
  busyLabel?: string
  items: BulkActionMenuItem[]
}>()

const emit = defineEmits<{
  (e: 'select', key: string): void
  (e: 'clear'): void
}>()
</script>
