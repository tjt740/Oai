<template>
  <div ref="root" class="ac-results" :class="{ 'ac-split': inline }">
    <div v-if="mode === 'list'" ref="tableWrap" class="ac-table-wrap" tabindex="0" role="region" aria-label="账号列表，可横向和纵向滚动">
      <table class="ac-table" :style="{ minWidth: tableMinWidth + 'px', '--actions-width': actionWidth + 'px' }">
        <thead>
          <tr>
            <th class="ac-check-cell">
              <input type="checkbox" class="ac-check" aria-label="全选本页" title="全选本页"
                :checked="allSelected" :indeterminate="someSelected" :disabled="!selectable.length"
                @change="emit('toggleAll', !allSelected)" />
            </th>
            <th v-for="column in columns" :key="column.key" :data-column-key="column.key"
              :style="{ width: columnWidth(column) }">
              {{ column.label }}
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
          <tr v-for="email in batchEmails" :key="'batch:' + email" class="ac-batch-row">
            <td class="ac-check-cell" />
            <td v-for="column in columns" :key="column.key" :data-column-key="column.key">
              <span v-if="column.key === 'email'" class="ac-batch-email">{{ email.slice(0, email.indexOf('@')) }}<wbr>{{ email.slice(email.indexOf('@')) }}</span>
              <span v-else-if="column.key === 'status'" class="ac-status" data-tone="disabled" title="本批记录，尚未确认保存">未确认</span>
              <span v-else class="ac-batch-empty" aria-hidden="true">—</span>
            </td>
            <td class="ac-action-cell"><span title="本批只读记录，详情见进度抽屉">只读</span></td>
          </tr>
          <AccountTableRow v-for="item in items" :key="item.id" :item="item"
            :group="groupLabel(item.group_id)" :columns="columns"
            :selected="isSelected(item.id)" :recharge-busy="rechargeBusyId === item.id"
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
              <span class="ac-name">{{ accountPrimaryText(item) }}</span>
              <span class="ac-subtitle">{{ accountTypeText(item) }} · {{ groupLabel(item.group_id) }}</span>
              <span class="ac-split-credit">{{ openAIAPIKeyPreviewText(item) }} ·
                <span :class="{ 'ac-balance': item.openai_api_key?.balance != null }">{{ openAIAPIKeyBalanceText(item) }}</span>
              </span>
            </span>
            <AccountTag :item="item" kind="status" />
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
import type { Account } from '@/api/accounts'
import ModalShell from '@/components/ai/ModalShell.vue'
import { getJsonPreference, preferenceKeys, setJsonPreference } from '@/lib/preferences'
import AccountAvatar from './AccountAvatar.vue'
import AccountColumnPicker from './AccountColumnPicker.vue'
import AccountDetail from './AccountDetail.vue'
import AccountGridCard from './AccountGridCard.vue'
import AccountIcon from './AccountIcon.vue'
import AccountTableRow from './AccountTableRow.vue'
import { provideClaimClock } from './useClaimClock'
import AccountTag from './AccountTag.vue'
import {
  ACCOUNT_COLUMN_MAP, BILLING_COLUMNS, DEFAULT_VISIBLE_COLUMNS, normalizeAccountColumnOrder,
  type AccountColumnKey, type AccountColumnDefinition,
} from './accountColumns'
import type { AccountsViewMode } from './accountPageLifecycleRuntime'
import { accountPrimaryText, accountTypeText, openAIAPIKeyBalanceText, openAIAPIKeyPreviewText, statusCategory, statusText } from './viewUtils'

const props = defineProps<{
  items: Account[]
  batchEmails: string[]
  mode: AccountsViewMode
  groupLabel: (id?: string) => string
  allSelected: boolean
  isSelected: (id: string) => boolean
  apiKeyBusyId: string
  apiKeyAutoBusyId: string
  rechargeBusyId: string
}>()
const emit = defineEmits<{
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
  list.value?.querySelectorAll('button')[index]?.focus()
  if (inline.value) activeId.value = props.items[index].id
}

function step(offset: number) {
  const index = activeIndex.value + offset
  if (!props.items[index]) return
  activeId.value = props.items[index].id
  list.value?.querySelectorAll('button')[index]?.scrollIntoView({ block: 'nearest' })
}

watch(() => props.batchEmails.length > 0, visible => {
  if (visible && tableWrap.value) tableWrap.value.scrollTop = 0
})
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
// Older saved layouts do not yet have preferences for newer columns.
if (Array.isArray(stored) && Array.isArray(oldLayout)) {
  for (const key of ['login_network', ...BILLING_COLUMNS] as AccountColumnKey[]) {
    if (!oldLayout.includes(key)) stored.push(key)
  }
}
const visible = ref(Array.isArray(stored)
  ? order.value.filter(key => key === 'email' || stored.includes(key))
  : [...DEFAULT_VISIBLE_COLUMNS])
const visibleKeys = computed(() => order.value.filter(key => visible.value.includes(key)))
const columns = computed(() => visibleKeys.value.map(key => ACCOUNT_COLUMN_MAP[key]))
const actionWidth = computed(() => width.value < 422 ? 64 : 118)
const tableMinWidth = computed(() => 46 + actionWidth.value + columns.value.reduce((sum, column) => sum + column.width, 0))

function columnWidth(column: AccountColumnDefinition) {
  if (columns.value.length === 1) return undefined
  // Keep the account column compact even in a maximised window.
  const extra = Math.max(0, width.value - tableMinWidth.value - 2)
  const share = column.key === 'email' ? 0 : extra / Math.max(1, columns.value.length - 1)
  return (column.width + share) + 'px'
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

<style scoped>
.ac-batch-row td { height: 44px; padding-block: 5px; }
.ac-batch-email { overflow-wrap: anywhere; line-height: 1.3; display: block; }
.ac-batch-empty { color: var(--hint); opacity: .45; }
.ac-batch-row .ac-action-cell { color: var(--hint); font-size: 12px; padding-left: 10px; }
</style>
