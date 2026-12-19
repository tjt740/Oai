<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import apiClient from '@/api/client'
import { useBalanceRefreshStore } from '@/stores/balanceRefresh'
import BalanceRefreshProgress from './accounts/BalanceRefreshProgress.vue'
import AccountIcon from './accounts/AccountIcon.vue'
import OverviewTrend from './OverviewTrend.vue'
const balanceRefresh = useBalanceRefreshStore()

type AmountField = 'total_granted' | 'total_used' | 'balance'
type Row = {
  plan: string
  count: number
  keys: number
  read: number
  normal: number
  limited: number
  abnormal: number
  disabled: number
  today: number
  week: number
  month: number
  last_created: string
  last_checked: string
  amounts: Record<string, Partial<Record<AmountField, string | number>>>
}

const tabs = [
  { id: 'quota', title: 'API 额度' },
  { id: 'status', title: '账号状态' },
  { id: 'time', title: '时间统计' },
] as const
type Buckets = Partial<Record<'expired' | 'week' | 'month' | 'later' | 'permanent' | 'unknown', number>>
type Overview = {
  as_of: string
  missing?: Record<AmountField, number>
  incomplete?: number
  plans: Row[]
  totals: Row
  days: {date: string; count: number}[]
  expiry: {keys: Buckets; credits: Buckets}
}

const tab = ref<typeof tabs[number]['id']>('quota')
const span = ref<7 | 30>(7)
const report = ref<Overview>()
const totals = computed(() => report.value && formatRow(report.value.totals))
const rows = computed(() => report.value && totals.value ? [...report.value.plans.map(formatRow), totals.value] : [])
const days = computed(() => report.value?.days.slice(-span.value) ?? [])
const metrics = [
  { field: 'total_granted', title: 'API 总额度', value: 'granted', tone: 'grant' },
  { field: 'total_used', title: '本月 API 用量', value: 'used', tone: 'used' },
  { field: 'balance', title: 'API 可用余额', value: 'balance', tone: 'good' },
] as const
const amountStats = computed(() => metrics.map(metric => {
  const summary = report.value
  const missing = summary?.missing?.[metric.field] ??
    (metric.field === 'balance' && summary ? summary.totals.count - summary.totals.read : undefined)
  return { ...metric, missing }
}))
const expiring = computed(() => (report.value?.expiry.keys.week ?? 0) + (report.value?.expiry.credits.week ?? 0))
const unknownExpiry = computed(() => {
  const expiry = report.value?.expiry
  return [
    expiry?.keys.unknown && `${expiry.keys.unknown} 个 Key`,
    expiry?.credits.unknown && `${expiry.credits.unknown} 个账号的剩余额度`,
  ].filter(Boolean).join('、')
})
const refreshBlocked = computed(() => balanceRefresh.busy || balanceRefresh.rows.size > 0 || !totals.value?.count)
const failed = ref(false)
const loading = ref(false)
const number = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function money(row: Row, field: AmountField) {
  const amounts = Object.entries(row.amounts).sort().flatMap(([unit, values]) => {
    const value = values[field]
    return value == null ? [] : [unit + ' ' + number.format(Number(value))]
  })
  return amounts.join('\n')
}

function formatRow(row: Row) {
  return {
    ...row,
    granted: money(row, 'total_granted'),
    used: money(row, 'total_used'),
    balance: money(row, 'balance'),
  }
}

function planTone(plan: string) {
  if (plan.startsWith('Pro')) return 'pro'
  if (plan === 'Plus') return 'plus'
  if (['Team', 'Business', 'Enterprise', 'Edu'].includes(plan)) return 'team'
  return ''
}

let reloadRequested = false
async function load() {
  if (loading.value) { reloadRequested = true; return }
  loading.value = true
  try {
    report.value = await apiClient.get<never, Overview>('/api/accounts/overview')
    failed.value = false
  } catch {
    failed.value = true
  } finally {
    loading.value = false
    if (reloadRequested) { reloadRequested = false; void load() }
  }
}

function refreshVisible() {
  if (document.visibilityState === 'visible') void load()
}
let timer: number
onMounted(() => {
  void load()
  timer = window.setInterval(refreshVisible, 60000)
  document.addEventListener('visibilitychange', refreshVisible)
})
onUnmounted(() => {
  window.clearInterval(timer)
  document.removeEventListener('visibilitychange', refreshVisible)
})
</script>

<template>
  <div class="overview">
    <div v-if="failed" role="alert" class="notice">
      {{ report ? '刷新失败，当前显示上次统计结果' : '账号统计加载失败' }}
      <button type="button" :disabled="loading" @click="load">重新加载</button>
    </div>
    <template v-if="report && totals">
      <div class="toolbar">
        <div class="timestamps">
          <span><AccountIcon name="clock" :size="16" /> 本地统计 {{ report.as_of }}（北京时间）</span>
          <span>最近一次余额检查 {{ totals.last_checked || '暂无记录' }}</span>
        </div>
        <div class="actions">
          <button v-if="report.incomplete" type="button" class="retry" :disabled="refreshBlocked"
            title="仅重新查询缺少总额度、本月用量或余额的账号，不创建 Key" @click="balanceRefresh.start('missing')">
            重试未获取数据（{{ report.incomplete }} 个账号）
          </button>
          <button type="button" :disabled="refreshBlocked"
            title="查询全部账号的 API 余额、总额度和本月用量" @click="balanceRefresh.start()">
            <AccountIcon name="refresh" :size="15" :class="{ 'animate-spin': balanceRefresh.busy }" />
            {{ balanceRefresh.busy ? '正在刷新…' : '刷新全部余额' }}
          </button>
        </div>
      </div>
      <BalanceRefreshProgress class="!m-0" @updated="load" />
      <section class="panel" aria-label="账号汇总">
        <div class="stats">
          <div>
            <span>账号总数</span>
            <strong>{{ totals.count }}</strong>
            <small><i class="dot good" />正常 {{ totals.normal }} · {{ report.plans.length }} 种套餐</small>
          </div>
          <div>
            <span>已配置 Key</span>
            <strong>{{ totals.keys }} <em>/ {{ totals.count }}</em></strong>
            <RouterLink v-if="totals.keys < totals.count" :to="{ name: 'accounts', query: { api_missing: 'key' } }">
              未配置 Key {{ totals.count - totals.keys }} 个 <AccountIcon name="next" :size="14" />
            </RouterLink>
            <small v-else>{{ totals.count ? '已全部配置' : '暂无账号' }}</small>
          </div>
          <div v-for="metric in amountStats" :key="metric.field">
            <span>{{ metric.title }}</span>
            <strong :class="totals[metric.value] ? metric.tone : 'unavailable'">{{ totals[metric.value] || '—' }}</strong>
            <RouterLink v-if="metric.missing" :to="{ name: 'accounts', query: { api_missing: metric.field } }"
              :aria-label="'筛选未获取' + metric.title + '的账号，共 ' + metric.missing + ' 个'">
              未获取 {{ metric.missing }} 个 <AccountIcon name="next" :size="14" />
            </RouterLink>
            <small v-else-if="!totals.count">暂无账号</small>
            <small v-else-if="metric.missing === 0">已全部获取</small>
            <small v-else>{{ totals[metric.value] ? '已获取' : '未获取' }}</small>
          </div>
        </div>
        <div class="explanation">
          <p>总额度是平台授予的额度。本月用量按查询时的 UTC 自然月统计。平台直接返回可用余额，不能用总额度减去本月用量推算。</p>
          <p>页面可见时每分钟重读本地记录。金额分币种汇总，缺失项不计入合计。刷新余额不会创建 Key。</p>
        </div>
      </section>

      <section class="panel breakdown">
        <header>
          <h3>套餐权益</h3>
          <div class="switch" role="group" aria-label="套餐统计维度">
            <button v-for="item in tabs" :key="item.id" :aria-pressed="tab === item.id"
              type="button" @click="tab = item.id">{{ item.title }}</button>
          </div>
        </header>
        <div class="scroll" tabindex="0">
          <table :aria-label="'套餐权益 · ' + tabs.find(item => item.id === tab)?.title">
            <thead>
              <tr>
                <th>套餐</th><th>账号数</th>
                <template v-if="tab === 'quota'">
                  <th>已配置 Key</th><th>已获取余额</th><th>API 总额度</th><th>本月 API 用量</th><th>可用余额</th>
                </template>
                <template v-else-if="tab === 'status'">
                  <th>正常</th><th>限流</th><th>异常</th><th>已禁用</th><th>未配置 Key</th>
                </template>
                <template v-else>
                  <th>今日新增</th><th>7 天新增</th><th>30 天新增</th><th>最近创建</th><th>最近检查额度</th>
                </template>
              </tr>
            </thead>
            <tbody v-if="totals.count">
              <tr v-for="row in rows" :key="row.plan" :class="{ total: row === totals }">
                <th scope="row">
                  <span v-if="row !== totals" class="tag" :class="planTone(row.plan)">{{ row.plan }}</span>
                  <template v-else>合计</template>
                </th>
                <td>
                  <span v-if="row !== totals" class="ratio" aria-hidden="true"><i :style="{ width: row.count / totals.count * 100 + '%' }" /></span>
                  {{ row.count }}
                </td>
                <template v-if="tab === 'quota'">
                  <td>{{ row.keys }}</td><td>{{ row.read }} <span class="muted">/ {{ row.count }}</span></td>
                  <td v-for="metric in metrics" :key="metric.field" :class="row[metric.value] ? metric.tone : 'muted'">
                    {{ row[metric.value] || '未获取' }}
                  </td>
                </template>
                <template v-else-if="tab === 'status'">
                  <td class="good">{{ row.normal }}</td><td :class="{ used: row.limited }">{{ row.limited }}</td>
                  <td :class="{ bad: row.abnormal }">{{ row.abnormal }}</td>
                  <td>{{ row.disabled }}</td><td>{{ row.count - row.keys }}</td>
                </template>
                <template v-else>
                  <td>{{ row.today }}</td><td>{{ row.week }}</td><td>{{ row.month }}</td>
                  <td>{{ row.last_created || '—' }}</td><td>{{ row.last_checked || '—' }}</td>
                </template>
              </tr>
            </tbody>
            <tbody v-else><tr><td colspan="7" class="empty">暂无账号</td></tr></tbody>
          </table>
        </div>
      </section>

      <div class="details">
        <section class="panel trend">
          <header>
            <h3>新增账号</h3>
            <div class="switch" role="group" aria-label="新增统计周期">
              <button v-for="n in ([7, 30] as const)" :key="n" type="button"
                :aria-pressed="n === span" @click="span = n">{{ n }} 天</button>
            </div>
          </header>
          <p>近 {{ span }} 天新增 <strong>{{ span === 7 ? totals.week : totals.month }}</strong> 个，今日新增 {{ totals.today }} 个</p>
          <OverviewTrend :key="span" :days="days" />
        </section>
        <section class="panel expiry">
          <header><h3>有效期分布</h3><span class="muted">未来 7 天</span></header>
          <div v-if="!expiring" class="expiry-empty">
            <AccountIcon name="calendar" :size="28" />
            <strong>未来 7 天暂无已知到期项</strong>
            <p>API Key 和剩余额度的到期数量均为 0</p>
          </div>
          <table v-else aria-label="有效期分布">
            <thead><tr><th>到期时间</th><th>API Key（个）</th><th>剩余额度（账号）</th></tr></thead>
            <tbody>
              <tr>
                <th scope="row">未来 7 天内</th>
                <td>{{ report.expiry.keys.week ?? 0 }}</td>
                <td>{{ report.expiry.credits.week ?? 0 }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="unknownExpiry" class="expiry-note">
            {{ unknownExpiry }}的到期时间未知，未计入统计。
          </p>
        </section>
      </div>
    </template>
    <div v-else-if="loading" class="panel empty" role="status">正在汇总账号数据…</div>
  </div>
</template>

<style scoped>
.overview {
  --line: hsl(var(--border));
  --surface: hsl(var(--card));
  --faint: hsl(var(--muted) / .52);
  --soft: color-mix(in srgb, hsl(var(--muted-foreground)) 70%, hsl(var(--foreground)));
  --blue: #3368c9;
  --green: #10754d;
  --orange: #9c5407;
  --red: #bf4242;
  --purple: #7956c6;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  container-type: inline-size;
  gap: clamp(12px, 1.6vw, 16px);
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}
html[data-theme="dark"] .overview {
  --blue: #91b8ff;
  --green: #67d6ab;
  --orange: #f3b76a;
  --red: #ff9191;
  --purple: #be9aff;
}
.panel { border: 1px solid var(--line); border-radius: 14px; overflow: hidden; }
.toolbar, .actions, .timestamps span, .actions button { display: flex; align-items: center; }
.toolbar { flex-wrap: wrap; justify-content: space-between; gap: 12px; }
.timestamps { display: grid; gap: 3px; color: var(--soft); font-size: 13px; }
.timestamps span { gap: 6px; }
.timestamps span:first-child { color: hsl(var(--foreground)); font-size: 14px; font-weight: 500; }
.actions { gap: 8px; flex-wrap: wrap; }
.actions button { gap: 6px; padding: 8px 12px; border: 1px solid var(--line); border-radius: 8px; font-weight: 500; }
.actions .retry { color: var(--blue); border-color: color-mix(in srgb, currentColor 32%, var(--line)); }
.actions button:hover:enabled { background: var(--faint); }
.actions button:disabled { opacity: .6; }
.stats { display: grid; grid-template-columns: .95fr .95fr repeat(3, 1.1fr); padding-block: 18px; }
.stats > div { display: flex; flex-direction: column; min-width: 0; align-items: flex-start; padding-inline: clamp(12px, 1.7cqw, 24px); overflow-wrap: anywhere; }
.stats > div + div { border-left: 1px solid var(--line); }
.stats > div > span { font-weight: 500; color: var(--soft); }
.stats strong { font-size: clamp(20px, 2.2cqw, 28px); font-weight: 600; line-height: 1.35; margin: 5px 0 6px; letter-spacing: -.03em; white-space: pre-line; }
.stats em { font-weight: 400; font-size: 16px; font-style: normal; color: var(--soft); }
.stats small, p, .muted, .unavailable { color: var(--soft); font-size: 14px; }
.stats a, .stats small { margin-top: auto; font-size: 13px; line-height: 22px; }
.stats a { display: inline-flex; align-items: center; gap: 2px; color: var(--blue); font-weight: 500; }
.stats a:hover { text-decoration: underline; text-underline-offset: 3px; }
.explanation { border-top: 1px solid var(--line); background: var(--faint); padding: 10px clamp(12px, 1.7cqw, 24px); line-height: 1.7; }
.explanation p { font-size: 13px; }
.dot { background: currentColor; width: 7px; height: 7px; display: inline-block; margin: 0 5px 1px 0; border-radius: 50%; }
.good { color: var(--green); }
.used { color: var(--orange); }
.grant { color: var(--blue); }
.bad, .notice { color: var(--red); }
.notice button { margin-left: 12px; text-decoration: underline; }
header { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
header { padding: 12px 20px; min-height: 58px; }
h3 { font-weight: 600; font-size: 16px; }
.switch { display: inline-flex; padding: 3px; border-radius: 9px; background: hsl(var(--muted)); }
.switch button { padding: 5px 13px; border-radius: 7px; color: var(--soft); font-size: 14px; line-height: 20px; }
.switch button:hover { color: inherit; }
.switch button[aria-pressed="true"] { color: inherit; background: var(--surface); font-weight: 500; box-shadow: 0 1px 4px rgb(0 0 0 / 10%); }
.scroll { overflow-x: auto; }
table { width: 100%; border-spacing: 0; border-collapse: separate; white-space: pre; }
th, td { padding: 11px clamp(10px, 1.6cqw, 22px); text-align: right; border-top: 1px solid var(--line); font-weight: 400; }
th:first-child { text-align: left; }
thead th { background: var(--faint); color: var(--soft); font-size: 14px; line-height: 20px; font-weight: 500; padding-block: 10px; }
tbody tr:not(.total):hover { background: var(--faint); }
.total th, .total td { font-weight: 600; background: var(--faint); }
.empty { padding: 40px; text-align: center; color: var(--soft); }
.tag { display: inline-block; font-size: 14px; font-weight: 500; border-radius: 6px; padding: 3px 9px; background: color-mix(in srgb, currentColor 9%, transparent); color: var(--soft); }
.plus { color: var(--blue); }
.pro { color: var(--purple); }
.team { color: var(--green); }
.ratio, .ratio i { display: inline-block; width: 46px; height: 5px; border-radius: 6px; background: hsl(var(--muted)); vertical-align: middle; text-align: left; margin-right: 6px; }
.ratio i { display: block; background: var(--blue); min-width: 2px; opacity: .8; }
.details { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 16px; }
.expiry { display: flex; flex-direction: column; }
.expiry-empty { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; gap: 6px; padding: 10px 12px 24px; }
.expiry-empty svg { color: var(--green); margin-bottom: 6px; }
.expiry-note { font-size: 13px; padding: 10px 16px; border-top: 1px solid var(--line); margin-top: auto; }
.trend p { padding-inline: 20px; }
.trend strong { color: hsl(var(--foreground)); font-size: 17px; }
@container (max-width: 880px) {
  .ratio { display: none; }
  .stats { grid-template-columns: repeat(6, minmax(0, 1fr)); padding-block: 0; }
  .stats > div { grid-column: span 3; padding-block: 12px; }
  .stats > div:nth-child(3) { border-left: 0; }
  .stats > div:nth-child(n+3) { grid-column: span 2; border-top: 1px solid var(--line); }
}
@container (max-width: 800px) {
  .details { grid-template-columns: minmax(0, 1fr); }
  .scroll th:first-child { position: sticky; left: 0; background: var(--surface); box-shadow: 1px 0 var(--line); }
}
@container (max-width: 540px) {
  .stats strong { font-size: 18px; }
  .stats > div:nth-child(n+3) { grid-column: span 3; }
  .stats > div:last-child { grid-column: 1 / -1; border-left: 0; display: grid; grid-template-columns: 1fr auto; align-items: center; }
  .stats > div:last-child strong { grid-row: 2; margin-bottom: 0; }
  .stats > div:last-child :is(a, small) { grid-column: 2; grid-row: 1 / 3; margin: 0; }
  .switch button { padding-inline: 8px; font-size: 13px; }
  .actions button { font-size: 13px; padding-inline: 9px; }
  header, .trend p { padding-inline: 14px; }
  .timestamps span:first-child { font-size: 13px; }
  .expiry table { white-space: normal; font-size: 13px; }
  .expiry th { font-size: 13px; padding-inline: 6px; }
}
</style>
