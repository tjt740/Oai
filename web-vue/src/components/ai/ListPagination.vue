<template>
  <div
    v-if="totalCount > 0"
    class="flex flex-col gap-3 border-t border-border/60 pt-4 md:flex-row md:items-center md:justify-between"
  >
    <div class="text-xs text-muted-foreground">
      当前展示 {{ visibleCount }} / {{ totalCount }} {{ unit }}
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <span class="text-xs text-muted-foreground">每页</span>
      <div class="w-[110px] shrink-0">
        <form v-if="editingSize" class="flex items-center gap-2" @submit.prevent="applyCustomSize"
          @keydown.esc.prevent="editingSize = false">
          <input ref="sizeInput" v-model="draftSize" type="number" inputmode="numeric" required
            :min="1" :max="customPageSizeMax" step="1" :disabled="disabled"
            class="ui-input-sm min-w-0 flex-1 px-2 tabular-nums" aria-label="自定义每页数量"
            :placeholder="`1–${customPageSizeMax}`" :title="`输入 1–${customPageSizeMax} 的整数，回车应用`" />
          <button type="submit" class="shrink-0 text-xs text-primary font-medium" :disabled="disabled">确定</button>
        </form>
        <GroupedSelectMenu
          v-else
          :model-value="String(pageSize)"
          :groups="pageSizeMenuGroups"
          :placement="placement"
          :aria-label="`${unit}每页数量`"
          :disabled="disabled"
          @update:model-value="setPageSize"
        />
      </div>
      <Button
        size="sm"
        variant="outline"
        :disabled="disabled || safePage <= 1"
        @click="emit('update:page', safePage - 1)"
      >
        上一页
      </Button>
      <span class="text-sm text-muted-foreground tabular-nums">{{ safePage }} / {{ pageCount }}</span>
      <Button
        size="sm"
        variant="outline"
        :disabled="disabled || safePage >= pageCount"
        @click="emit('update:page', safePage + 1)"
      >
        下一页
      </Button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { Button } from 'nanocat-ui'
import GroupedSelectMenu from '../ui/GroupedSelectMenu.vue'

type MenuPlacement = 'auto' | 'top' | 'bottom' | 'left' | 'right' | 'up' | 'down'

const props = withDefaults(defineProps<{
  page: number
  pageSize: number
  totalCount: number
  pageSizeOptions?: number[]
  customPageSizeMax?: number
  unit?: string
  disabled?: boolean
  placement?: MenuPlacement
}>(), {
  pageSizeOptions: () => [20, 50, 100],
  unit: '条',
  disabled: false,
  placement: 'auto',
})

const emit = defineEmits<{
  (e: 'update:page', value: number): void
  (e: 'update:pageSize', value: number): void
}>()

const pageCount = computed(() => Math.max(1, Math.ceil(props.totalCount / Math.max(1, props.pageSize))))
const safePage = computed(() => Math.min(pageCount.value, Math.max(1, props.page)))
const startIndex = computed(() => (props.totalCount ? (safePage.value - 1) * props.pageSize + 1 : 0))
const endIndex = computed(() => Math.min(props.totalCount, safePage.value * props.pageSize))
const visibleCount = computed(() => (props.totalCount ? Math.max(0, endIndex.value - startIndex.value + 1) : 0))
const editingSize = ref(false)
const sizeInput = ref<HTMLInputElement>()
const draftSize = ref<number | string>(props.pageSize)
const pageSizeMenuGroups = computed(() => {
  const sizes = props.customPageSizeMax
    ? [...new Set([...props.pageSizeOptions, props.pageSize])].sort((a, b) => a - b)
    : props.pageSizeOptions
  const options = sizes.map(value => ({ label: `${value} / 页`, value: String(value) }))
  if (props.customPageSizeMax) options.push({ label: '自定义…', value: 'custom' })
  return [{ options }]
})

function applyCustomSize() {
  const size = Number(draftSize.value)
  if (!props.customPageSizeMax || !Number.isInteger(size) || size < 1 || size > props.customPageSizeMax) return
  editingSize.value = false
  emit('update:pageSize', size)
}

function setPageSize(value: string | string[]) {
  const rawValue = Array.isArray(value) ? value[0] : value
  if (rawValue === 'custom' && props.customPageSizeMax) {
    draftSize.value = props.pageSize
    editingSize.value = true
    void nextTick(() => sizeInput.value?.select())
    return
  }
  const next = Number(rawValue)
  if (!Number.isFinite(next) || next <= 0) return
  emit('update:pageSize', next)
}
</script>
