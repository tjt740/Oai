<template>
  <button type="button" class="ac-filter-button" :aria-pressed="!!searchEmails" @click="openEmails()">
    <AccountIcon name="list" />批量查询
  </button>
  <button type="button" class="ac-filter-button" aria-label="筛选创建时间" :aria-pressed="!!rangeLabel(filters)" @click="openRange">
    <AccountIcon name="calendar" />创建时间
  </button>

  <ModalShell :open="!!panel" :max-width="panel === 'emails' ? '42rem' : '30rem'" close-on-backdrop @close="close">
    <form @submit.prevent="apply" @keydown.esc.prevent="close">
      <ModalHeader :title="panel === 'emails' ? '批量查询邮箱' : '筛选创建时间'"
        :subtitle="panel === 'emails' ? '支持换行、空格、逗号或分号分隔，精确匹配，自动去重。' : '按列表显示的本地时间筛选，包含起止分钟，可只填一端。'"
        @close="close" />
      <ModalBody class="space-y-3 text-sm">
        <template v-if="panel === 'emails'">
          <textarea ref="emailInput" v-model="text" class="ui-textarea-sm font-mono ac-email-query" rows="10"
            spellcheck="false" autocomplete="off" autocapitalize="none" aria-label="查询邮箱" :placeholder="'one@example.com\ntwo@example.com'"
            @keydown.ctrl.enter.prevent="apply" @keydown.meta.enter.prevent="apply" />
          <p class="text-xs text-muted-foreground" aria-live="polite">
            共 {{ parsed.emails.length }} 个不同邮箱<span v-if="parsed.duplicates">，已去重 {{ parsed.duplicates }} 条</span>
          </p>
        </template>
        <template v-else>
          <div class="flex flex-wrap gap-2">
            <button v-for="shortcut in shortcuts" :key="shortcut.label" type="button"
              class="rounded-md bg-muted px-3 py-1.5 text-xs hover:text-primary" @click="preset(shortcut.days, shortcut.offset)">
              {{ shortcut.label }}
            </button>
          </div>
          <label class="block"><span class="ui-field-label">开始时间</span>
            <input ref="startInput" v-model="start" type="datetime-local" class="ui-input-sm w-full min-w-0" :min="localMinute(0)" max="9999-12-31T23:59" />
          </label>
          <label class="block"><span class="ui-field-label">结束时间</span>
            <input v-model="end" type="datetime-local" class="ui-input-sm w-full min-w-0" :min="localMinute(0)" max="9999-12-31T23:59" />
          </label>
        </template>
        <p v-if="error" role="alert" class="text-xs text-destructive">{{ error }}</p>
      </ModalBody>
      <ModalFooter>
        <Button size="sm" variant="outline" type="button" @click="close">取消</Button>
        <Button size="sm" variant="primary" type="submit" :disabled="!canApply">
          {{ panel === 'emails' ? '查询' : '应用筛选' }}
        </Button>
      </ModalFooter>
    </form>
  </ModalShell>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { Button } from 'nanocat-ui'
import ModalShell from '@/components/ai/ModalShell.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import type { DirectoryFilters } from '@/api/accounts'
import AccountIcon from './AccountIcon.vue'
import { localMinute, parseEmails, rangeLabel, timeRange } from './directoryFilters'

const filters = defineModel<DirectoryFilters>({ required: true })
const props = defineProps<{ searchEmails?: string[] }>()
const emit = defineEmits<{ 'emails-applied': [] }>()
const panel = ref<'emails' | 'range' | ''>('')
const text = ref('')
const start = ref('')
const end = ref('')
const emailInput = ref<HTMLTextAreaElement>()
const startInput = ref<HTMLInputElement>()
const parsed = computed(() => parseEmails(text.value))
const error = computed(() => panel.value === 'emails' ? parsed.value.error
  : start.value && end.value && start.value > end.value ? '开始时间不能晚于结束时间' : '')
const canApply = computed(() => !error.value && (panel.value === 'emails' ? !!parsed.value.emails.length : !!(start.value || end.value)))
const shortcuts = [
  { label: '今天', days: 1, offset: 0 }, { label: '昨天', days: 1, offset: 1 }, { label: '近 7 天', days: 7, offset: 0 },
]

function preset(days: number, offset: number) {
  const date = new Date()
  date.setDate(date.getDate() - offset)
  end.value = localMinute(date.setHours(23, 59, 0, 0) / 1000)
  date.setDate(date.getDate() - days + 1)
  start.value = localMinute(date.setHours(0, 0, 0, 0) / 1000)
}

function openEmails(value?: string) {
  text.value = value ?? props.searchEmails?.join('\n') ?? filters.value.emails?.join('\n') ?? ''
  panel.value = 'emails'
  void nextTick(() => emailInput.value?.focus())
}

function openRange() {
  start.value = localMinute(filters.value.created_from)
  end.value = filters.value.created_until == null ? '' : localMinute(filters.value.created_until - 60)
  panel.value = 'range'
  void nextTick(() => startInput.value?.focus())
}

function close() {
  panel.value = ''
  text.value = ''
}

function apply() {
  if (!canApply.value) return
  filters.value = panel.value === 'emails'
    ? { ...filters.value, emails: parsed.value.emails }
    : { emails: filters.value.emails, ...timeRange(start.value, end.value) }
  if (panel.value === 'emails') emit('emails-applied')
  close()
}

defineExpose({ openEmails, openRange })
</script>

<style scoped>
.ac-email-query { min-height: 200px; max-height: 55dvh; resize: vertical; line-height: 1.6; }
</style>
