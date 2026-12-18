<template>
  <section v-if="task && (detail || bannerMode !== 'hidden')" class="login-progress ac-surface"
    :class="{ 'login-progress--collapsed': collapsed }" aria-label="协议登录进度">
    <div class="login-progress__head">
      <strong class="login-progress__title">
        <i :class="{ 'is-busy': busy }" aria-hidden="true" />
        {{ busy ? '协议登录中' : '协议登录已完成' }}
      </strong>
      <span class="login-progress__fraction">已处理 <b>{{ task.completed }}</b> / {{ task.total }}</span>
      <strong class="login-progress__percent">{{ percent }}%</strong>
      <span class="login-progress__time" :aria-label="'已用 ' + elapsed">
        <AccountIcon name="clock" :size="14" />{{ elapsed }}
      </span>
      <div v-if="!detail" class="login-progress__actions">
        <button type="button" aria-label="查看进度" @click="showAccounts('all')">
          查看进度 <AccountIcon name="next" :size="14" />
        </button>
        <button type="button" :aria-expanded="!collapsed" :aria-label="collapsed ? '展开登录进度' : '收起登录进度'"
          :title="collapsed ? '展开' : '收起'" @click="store.setBannerMode(collapsed ? 'expanded' : 'collapsed')">
          <AccountIcon :name="collapsed ? 'down' : 'up'" />
        </button>
        <button type="button" aria-label="关闭登录进度条" title="隐藏进度条，可从「添加账号 → 协议登录」继续查看"
          @click="store.setBannerMode('hidden')">
          <AccountIcon name="close" />
        </button>
      </div>
    </div>
    <template v-if="!collapsed">
      <div class="login-progress__bar" :class="{ segmented }" role="progressbar" aria-label="登录进度"
        :aria-valuenow="task.completed" :aria-valuemax="task.total || 1" :aria-valuemin="0">
        <template v-if="segmented">
          <i v-for="(tone, index) in segments" :key="index" :data-tone="tone" />
        </template>
        <template v-else>
          <i v-for="metric in metrics" :key="metric.label" :data-tone="metric.tone" :style="{ flexGrow: metric.count }" />
        </template>
      </div>
      <div class="login-progress__counts">
        <button v-for="metric in metrics" :key="metric.label" type="button" :data-tone="metric.tone"
          :aria-pressed="inlineDetails && filter === metric.filter" @click="showAccounts(metric.filter)">
          <i aria-hidden="true" />{{ metric.label }} <b>{{ metric.count }}</b>
        </button>
      </div>
    </template>
    <div v-else class="login-progress__summary">
      成功 <b data-tone="normal">{{ task.success }}</b>
      失败 <b data-tone="abnormal">{{ task.failed }}</b>
    </div>
    <small v-if="syncError" class="login-progress__sync-error" role="status">{{ syncError }}</small>
    <LoginAccountDetails v-if="inlineDetails && !collapsed" v-model:filter="filter" :task="task" />
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useBatchLoginStore } from '@/stores/batchLogin'
import AccountIcon from './AccountIcon.vue'
import LoginAccountDetails from './LoginAccountDetails.vue'

const props = defineProps<{ detail?: boolean; inlineDetails?: boolean }>()
const emit = defineEmits<{ view: [filter: 'all' | 'pending' | 'running' | 'success' | 'failed'] }>()
const filter = ref<'all' | 'success' | 'failed' | 'running' | 'pending'>('all')
function showAccounts(next: typeof filter.value) {
  if (props.inlineDetails) {
    filter.value = filter.value === next ? 'all' : next
    store.setBannerMode('expanded')
  } else emit('view', next)
}
const store = useBatchLoginStore()
const { task, bannerMode, busy, now, syncError } = storeToRefs(store)
const collapsed = computed(() => !props.detail && bannerMode.value === 'collapsed')
const percent = computed(() => task.value?.total ? Math.floor(task.value.completed * 100 / task.value.total) : 0)
const elapsed = computed(() => {
  const current = task.value
  if (!current) return '00:00'
  const seconds = Math.max(0, Math.floor((current.finished_at ?? now.value / 1000) - current.created_at))
  const parts = [Math.floor(seconds / 60) % 60, seconds % 60]
  if (seconds >= 3600) parts.unshift(Math.floor(seconds / 3600))
  return parts.map(value => String(value).padStart(2, '0')).join(':')
})
const metrics = computed(() => {
  const current = task.value
  if (!current) return []
  return [
    { label: '成功', count: current.success, tone: 'normal', filter: 'success' },
    { label: '失败', count: current.failed, tone: 'abnormal', filter: 'failed' },
    { label: '处理中', count: current.running, tone: 'running', filter: 'running' },
    { label: '等待中', count: current.pending, tone: 'disabled', filter: 'pending' },
  ] as const
})
// Only small batches use one segment per record. Larger batches use four proportional fills.
const segmented = computed(() => !!task.value?.total && task.value.total <= 32)
const segments = computed(() => metrics.value.flatMap(({ tone, count }) => Array.from({ length: count }, () => tone)))
</script>

<style scoped>
.login-progress {
  margin-bottom: 16px;
  padding: 9px 16px 7px;
  border: 1px solid color-mix(in srgb, var(--accent) 22%, hsl(var(--card)));
  border-radius: 12px;
  background: var(--selected);
  color: var(--hint);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.login-progress__head, .login-progress__title, .login-progress__time, .login-progress__actions,
.login-progress__summary, .login-progress button { display: flex; align-items: center; gap: 6px; }
.login-progress__head { gap: 12px; flex-wrap: wrap; }
.login-progress__title, .login-progress__fraction b { color: var(--ink); }
.login-progress__title { gap: 9px; font-size: 14px; }
.login-progress__title i, .login-progress__counts i {
  width: 7px; height: 7px; border-radius: 50%; background: var(--tone, var(--accent));
}
.login-progress__title .is-busy { box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 10%, transparent); }
.login-progress__percent { color: var(--accent); font-size: 15px; }
.login-progress__time { margin-left: auto; font-size: 12px; }
.login-progress__actions { gap: 2px; }
.login-progress button { justify-content: center; white-space: nowrap; min-height: 30px; border-radius: 7px; }
.login-progress button:hover { background: hsl(var(--card)); color: var(--ink); }
.login-progress__actions button { padding: 0 7px; }
.login-progress__actions button:first-child { color: var(--ink); gap: 2px; }
.login-progress [data-tone="running"] { --tone: var(--blue); }
.login-progress__bar { display: flex; height: 8px; margin: 8px 0 6px; border-radius: 4px; overflow: hidden; }
.login-progress__bar i { flex: 1 1 0; background: var(--tone); }
.login-progress__bar i[data-tone="running"] { background: color-mix(in srgb, var(--tone) 53%, hsl(var(--card))); }
.login-progress__bar i[data-tone="disabled"] { background: color-mix(in srgb, var(--tone) 22%, hsl(var(--card))); }
.login-progress__bar.segmented { gap: 3px; }
.login-progress__bar.segmented i { border-radius: 3px; }
.login-progress__counts { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); font-size: 12px; }
.login-progress__counts button { gap: 8px; }
.login-progress__counts button[aria-pressed="true"] { background:hsl(var(--card)); box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--tone) 40%,transparent); color:var(--tone); }
.login-progress__counts b { font-size: 17px; font-weight: 600; color: var(--tone); }
.login-progress__summary b { color: var(--tone); }
.login-progress__sync-error { display: block; color: var(--limited); font-size: 12px; overflow-wrap: anywhere; }
.login-progress--collapsed { padding-block: 6px; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 16px; }
.login-progress--collapsed .login-progress__head { display: contents; }
.login-progress--collapsed .login-progress__time { order: 1; }
.login-progress--collapsed .login-progress__actions { order: 2; }
.login-progress--collapsed .login-progress__sync-error { order: 3; width: 100%; }
@container (max-width: 675px) {
  .login-progress { padding: 8px 10px 6px; margin-bottom: 12px; }
  .login-progress__head, .login-progress--collapsed { gap: 4px 8px; }
  .login-progress--collapsed .login-progress__time { display: none; }
  .login-progress--collapsed .login-progress__actions { margin-left: auto; }
  .login-progress__bar.segmented { gap: 2px; }
  .login-progress__counts button { gap: 5px; }
  .login-progress__counts b { font-size: 15px; }
}
@container (max-width: 510px) {
  .login-progress__head, .login-progress--collapsed {
    display: grid;
    grid-template-columns: max-content max-content 1fr;
  }
  .login-progress--collapsed .login-progress__head { display: contents; }
  .login-progress .login-progress__actions { grid-area: 1 / 2 / 2 / 4; justify-self: end; order: 0; }
  .login-progress__counts i { display: none; }
  .login-progress__summary { justify-self: end; }
  .login-progress--collapsed .login-progress__sync-error { grid-column: 1 / -1; }
}
@container (max-width: 360px) {
  .login-progress__counts button { gap: 3px; font-size: 11px; }
  .login-progress__counts b { font-size: 13px; }
  .login-progress__summary { font-size: 11px; }
}
</style>
