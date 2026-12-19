<template>
  <div ref="root" class="ac-results" :class="{ 'ac-split': inline }">
    <div v-if="mode === 'list'" ref="tableWrap" class="ac-table-wrap" :class="{ 'ac-compact-actions': compactActions }"
      :style="{ '--actions-width': actionWidth + 'px' }" tabindex="0" role="region" aria-label="账号列表，可横向和纵向滚动">
      <table class="ac-table" :style="{ minWidth: tableMinWidth + 'px' }">
        <thead>
          <tr>
            <th class="ac-check-cell">
              <input type="checkbox" class="ac-check" aria-label="全选本页" title="全选本页"
                :checked="allSelected" :indeterminate="someSelected" :disabled="!selectable.length"
                @change="emit('toggleAll', !allSelected)" />
            </th>
            <th v-for="{ column, sortable, direction, next } in headers" :key="column.key"
              :data-column-key="column.key" :style="{ width: columnWidth(column) }"
              :aria-sort="direction ? (direction === 'asc' ? 'ascending' : 'descending') : undefined">
              <button v-if="sortable" type="button" class="ac-sort-heading"
                :title="next ? (next.sort_order === 'asc' ? '按此列升序排列' : '按此列降序排列') : '恢复默认排序'"
                @click="emit('update:sort', next)">
                {{ column.label }}<AccountIcon :name="direction ?? 'sort'" :size="15" />
              </button>
              <template v-else>{{ column.label }}</template>
            </th>
            <th class="ac-action-head">
              <div class="ac-row-tools">
                操作
                <AccountColumnPicker :order="order" :visible="visible" @save="saveColumns" />
              </div>
            </th>
          </tr>
        </thead>
        <tbody>
          <AccountTableRow v-for="item in items" :key="item.id" :item="item"
            :group="groupLabel(item.group_id)" :columns="columns"
            :selected="isSelected(item.id)" :recharge-busy="rechargeBusyId === item.id"
            :extracting="apiKeyBusyId === item.id" :key-busy="Boolean(apiKeyBusyId || apiKeyAutoBusyId)"
            @extract="emit('extract', $event)"
            @toggle="emit('toggle', $event)" @inspect="inspect" @edit="edit" @filter="emit('filter', $event)"
            @recharge="emit('recharge', $event)" @copy="copy" @copy-token="emit('copy-token', $event)" />
        </tbody>
      </table>
    </div>

    <div v-else-if="mode === 'split'" class="ac-list-pane">
      <label class="ac-select-page">
        <input type="checkbox" class="ac-check" :checked="allSelected" :indeterminate="someSelected"
          :disabled="!selectable.length" @change="emit('toggleAll', !allSelected)" />
        全选本页 <span>{{ items.length }} 个账号</span>
      </label>
      <div ref="list" class="ac-split-list">
        <div v-for="(item, index) in items" :key="item.id" class="ac-split-row"
          :class="{ 'ac-current': inline && index === activeIndex, 'ac-checked': isSelected(item.id) }">
          <input type="checkbox" class="ac-check" :checked="isSelected(item.id)" :disabled="item.is_demo"
            :aria-label="'选择 ' + accountPrimaryText(item)" @change="emit('toggle', item.id)" />
          <div class="ac-identity" :title="accountPrimaryText(item)">
            <AccountAvatar :text="accountPrimaryText(item)" />
            <span class="min-w-0 flex-1">
              <button v-if="item.email" type="button" class="ac-name ac-email" :title="'点击复制邮箱：' + item.email"
                @click.stop="copy(item.email, '邮箱')">{{ item.email }}</button>
              <span v-else class="ac-name">{{ accountPrimaryText(item) }}</span>
              <span class="ac-subtitle">{{ accountTypeText(item) }} · {{ groupLabel(item.group_id) }}</span>
              <span class="ac-split-credit">
                <span v-if="hasBalance(item) || item.openai_api_key?.has_key || item.openai_api_key?.has_platform_credentials">{{ openAIAPIKeyPreviewText(item) }} ·</span>
                <span v-if="hasBalance(item)" class="ac-balance">{{ openAIAPIKeyBalanceText(item) }}</span>
                <BalanceRefreshButton v-else :item="item" inline />
              </span>
            </span>
            <div class="ac-split-tags">
              <AccountTag :item="item" kind="status" />
              <AccountClaimTag :item="item" />
            </div>
          </div>
          <button class="ac-details" aria-label="查看详情" :aria-current="inline && index === activeIndex"
            @click="inspect(item)" @keydown.up.prevent="focusRow(index - 1)" @keydown.down.prevent="focusRow(index + 1)">详情</button>
        </div>
      </div>
    </div>

    <template v-else>
      <label class="ac-select-page">
        <input type="checkbox" class="ac-check" :checked="allSelected" :indeterminate="someSelected"
          :disabled="!selectable.length" @change="emit('toggleAll', !allSelected)" />
        全选本页 <span>本页 {{ items.length }} 个账号，按状态分组</span>
      </label>
      <div class="ac-board" :style="{ '--lanes': lanes.length }">
        <section v-for="lane in lanes" :key="lane.key" class="ac-lane" :data-tone="lane.key">
          <div class="ac-lane-head">
            <button :aria-expanded="!collapsed.has(lane.key)" :title="collapsed.has(lane.key) ? '展开' : '收起'"
              @click="toggleCollapsed(lane.key)">
              <i class="ac-dot" />{{ lane.label }} <span>{{ lane.items.length }}</span>
              <AccountIcon :name="collapsed.has(lane.key) ? 'next' : 'down'" :size="14" />
            </button>
            <input type="checkbox" class="ac-check" :checked="lane.all" :indeterminate="lane.some"
              :disabled="!lane.eligible.length" :aria-label="'全选本页' + lane.label + '账号'"
              @change="toggleLane(lane.eligible, !lane.all)" />
          </div>
          <div v-if="!collapsed.has(lane.key)" class="ac-lane-cards">
            <AccountGridCard v-for="item in lane.items" :key="item.id" :item="item"
              :group="groupLabel(item.group_id)" :selected="isSelected(item.id)" @inspect="inspect"
              @copy="copy" @toggle="emit('toggle', $event)" @filter="emit('filter', $event)" />
          </div>
        </section>
      </div>
    </template>

    <component :is="inline ? 'div' : ModalShell" v-if="active && (inline || opened)"
      v-bind="inline ? { class: 'ac-detail-pane' } : { open: true, closeOnBackdrop: true, maxWidth: '37rem', zIndex: 110 }"
      @close="opened = false">
      <AccountDetail class="ac-surface" :item="active" :index="activeIndex" :count="items.length"
        :group="groupLabel(active.group_id)" :closable="!inline" :extracting="apiKeyBusyId === active.id"
        :updating="apiKeyAutoBusyId === active.id" :recharging="rechargeBusyId === active.id"
        @close="opened = false" @step="step" @edit="edit" @copy="copy"
        @copy-token="emit('copy-token', $event)" @extract="emit('extract', $event)" @auto="emit('auto', $event)"
        @recharge="emit('recharge', $event)" />
    </component>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import type { Account, AccountSort } from '@/api/accounts'
import ModalShell from '@/components/ai/ModalShell.vue'
import { getJsonPreference, preferenceKeys, setJsonPreference } from '@/lib/preferences'
import AccountAvatar from './AccountAvatar.vue'
import AccountColumnPicker from './AccountColumnPicker.vue'
import AccountDetail from './AccountDetail.vue'
import AccountGridCard from './AccountGridCard.vue'
import AccountIcon from './AccountIcon.vue'
import AccountTableRow from './AccountTableRow.vue'
import { provideClaimClock } from './useClaimClock'
import AccountClaimTag from './AccountClaimTag.vue'
import BalanceRefreshButton from './BalanceRefreshButton.vue'
import { hasBalance } from './balanceAction'
import AccountTag from './AccountTag.vue'
import {
  ACCOUNT_COLUMN_MAP, accountVisibleColumns, normalizeAccountColumnOrder,
  type AccountColumnKey, type AccountColumnDefinition,
} from './accountColumns'
import type { AccountsViewMode } from './accountPageLifecycleRuntime'
import { isSortField, nextColumnSort } from './accountSort'
import { accountPrimaryText, accountTypeText, openAIAPIKeyBalanceText, openAIAPIKeyPreviewText, statusCategory, statusText } from './viewUtils'

const props = defineProps<{
  items: Account[]
  sort: AccountSort | null
  mode: AccountsViewMode
  groupLabel: (id?: string) => string
  allSelected: boolean
  isSelected: (id: string) => boolean
  apiKeyBusyId: string
  apiKeyAutoBusyId: string
  rechargeBusyId: string
}>()
const emit = defineEmits<{
  'update:sort': [sort: AccountSort | null]
  toggle: [id: string, checked?: boolean]
  toggleAll: [checked: boolean]
  edit: [item: Account]
  filter: [id: string]
  copy: [value: string, label: string]
  'copy-token': [item: Account]
  extract: [item: Account]
  auto: [item: Account]
  recharge: [item: Account]
}>()

provideClaimClock()

const root = ref<HTMLDivElement>()
const tableWrap = ref<HTMLDivElement>()
const list = ref<HTMLDivElement>()
const width = ref(0)
const opened = ref(false)
const activeId = ref('')
const inline = computed(() => props.mode === 'split' && width.value >= 760)
const activeIndex = computed(() => Math.max(0, props.items.findIndex(item => item.id === activeId.value)))
const active = computed(() => props.items[activeIndex.value])
const selectable = computed(() => props.items.filter(item => !item.is_demo))
const someSelected = computed(() => !props.allSelected && selectable.value.some(item => props.isSelected(item.id)))

const collapsed = ref(new Set<string>())
function toggleCollapsed(key: string) {
  if (collapsed.value.has(key)) collapsed.value.delete(key)
  else collapsed.value.add(key)
}

const lanes = computed(() => ['normal', 'limited', 'abnormal', 'disabled'].flatMap(key => {
  const items = props.items.filter(item => statusCategory(item) === key)
  if (!items.length) return []
  const eligible = items.filter(item => !item.is_demo)
  const selected = eligible.filter(item => props.isSelected(item.id)).length
  return [{ key, label: statusText(items[0]), items, eligible,
    all: selected > 0 && selected === eligible.length, some: selected > 0 && selected < eligible.length }]
}))

function toggleLane(items: Account[], checked: boolean) {
  items.forEach(item => emit('toggle', item.id, checked))
}

function inspect(item: Account) {
  activeId.value = item.id
  opened.value = !inline.value
}

function edit(item: Account) {
  opened.value = false
  emit('edit', item)
}

function copy(value: string, label: string) {
  emit('copy', value, label)
}

function focusRow(index: number) {
  if (!props.items[index]) return
  list.value?.querySelectorAll<HTMLButtonElement>('button.ac-details')[index]?.focus()
  if (inline.value) activeId.value = props.items[index].id
}

function step(offset: number) {
  const index = activeIndex.value + offset
  if (!props.items[index]) return
  activeId.value = props.items[index].id
  list.value?.querySelectorAll<HTMLButtonElement>('button.ac-details')[index]?.scrollIntoView({ block: 'nearest' })
}

watch(() => props.items, (items, previous) => {
  if (tableWrap.value && items[0]?.id !== previous[0]?.id) tableWrap.value.scrollTop = 0
  collapsed.value.clear()
  if (!items.some(item => item.id === activeId.value)) {
    activeId.value = ''
    opened.value = false
    if (list.value) list.value.scrollTop = 0
  }
})
watch(inline, () => { opened.value = false })

const oldLayout = getJsonPreference<unknown>(preferenceKeys.accountsColumnOrder, null)
const order = ref(normalizeAccountColumnOrder(oldLayout))
const stored = getJsonPreference<unknown>(preferenceKeys.accountsVisibleColumns, null)
const visible = ref(accountVisibleColumns(oldLayout, stored))
const visibleKeys = computed(() => order.value.filter(key => visible.value.includes(key)))
const columns = computed(() => visibleKeys.value.map(key => ACCOUNT_COLUMN_MAP[key]))
const headers = computed(() => columns.value.map(column => {
  const key = column.key
  const sortable = isSortField(key)
  return {
    column,
    sortable,
    direction: props.sort?.sort_by === key ? props.sort.sort_order : undefined,
    next: sortable ? nextColumnSort(props.sort, key) : null,
  }
}))
const compactActions = computed(() => width.value < 480)
const actionWidth = computed(() => compactActions.value ? 98 : 184)
const flexibleColumns = computed(() => columns.value.filter(c => !['type', 'status', 'claim_status'].includes(c.key)))
function baseWidth(column: AccountColumnDefinition) {
  if (column.key !== 'email' || width.value >= 510) return column.width
  // Keep the email clear of pinned actions, with room for status when it fits.
  const available = width.value - actionWidth.value - 46 - 2
  const withStatus = available - ACCOUNT_COLUMN_MAP.status.width
  return Math.min(column.width, withStatus >= 136 ? withStatus : Math.max(120, available))
}
const tableMinWidth = computed(() => 46 + actionWidth.value + columns.value.reduce((sum, column) => sum + baseWidth(column), 0))

function columnWidth(column: AccountColumnDefinition) {
  if (columns.value.length === 1) return undefined
  const extra = Math.max(0, width.value - tableMinWidth.value - 2)
  const share = flexibleColumns.value.includes(column) ? extra / flexibleColumns.value.length : 0
  return (baseWidth(column) + share) + 'px'
}

function saveColumns(next: AccountColumnKey[], shown: AccountColumnKey[]) {
  order.value = next
  visible.value = shown
  setJsonPreference(preferenceKeys.accountsColumnOrder, next)
  setJsonPreference(preferenceKeys.accountsVisibleColumns, shown)
}

// Changing column layout affects height. Apply width changes outside the observer's delivery cycle.
let resizeFrame = 0
const observer = new ResizeObserver(([entry]) => {
  cancelAnimationFrame(resizeFrame)
  const nextWidth = entry.contentRect.width
  if (nextWidth !== width.value) resizeFrame = requestAnimationFrame(() => { width.value = nextWidth })
})
onMounted(() => {
  if (!root.value) return
  width.value = root.value.clientWidth
  observer.observe(root.value)
})
onBeforeUnmount(() => {
  cancelAnimationFrame(resizeFrame)
  observer.disconnect()
})
onDeactivated(() => { opened.value = false })
</script>
