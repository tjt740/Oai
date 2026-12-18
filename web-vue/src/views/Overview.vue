<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import apiClient from '@/api/client'
import { useBalanceRefreshStore } from '@/stores/balanceRefresh'
import BalanceRefreshProgress from './accounts/BalanceRefreshProgress.vue'
import AccountIcon from './accounts/AccountIcon.vue'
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
const peak = computed(() => Math.max(1, ...days.value.map(day => day.count)))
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
      <div class="flex justify-end">
        <button class="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm disabled:opacity-50"
          :disabled="balanceRefresh.busy || balanceRefresh.rows.size > 0 || !totals.count"
          title="查询全部账号的实际 API 余额，并更新统计" @click="balanceRefresh.start()">
          <AccountIcon name="refresh" :size="15" :class="{ 'animate-spin': balanceRefresh.busy }" />
          {{ balanceRefresh.busy ? '正在刷新余额…' : '刷新全部余额' }}
        </button>
      </div>
      <BalanceRefreshProgress class="!m-0" @updated="load" />
      <section class="panel stats" aria-label="账号汇总">
        <div>
          <span>账号总数</span>
          <strong>{{ totals.count }}</strong>
          <small><i class="dot good" />正常 {{ totals.normal }} <b>·</b> {{ report.plans.length }} 种套餐</small>
        </div>
        <div>
          <span>已配置 Key</span>
          <strong>{{ totals.keys }} <em>/ {{ totals.count }}</em></strong>
          <small>未配置 {{ totals.count - totals.keys }} 个</small>
        </div>
        <div>
          <span>API 总额度</span>
          <strong :class="{ grant: totals.granted }">{{ totals.granted || '未读取' }}</strong>
          <small>本月已用 <span :class="{ used: totals.used }">{{ totals.used || '未读取' }}</span></small>
        </div>
        <div>
          <span>API 可用余额</span>
          <strong :class="{ good: totals.read }">{{ totals.balance || '未读取' }}</strong>
          <small>已读取 {{ totals.read }} 个 <b>·</b> 未读取 {{ totals.count - totals.read }} 个</small>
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
                  <th>已配置 Key</th><th>已读取账号</th><th>API 总额度</th><th>本月 API 用量</th><th>可用余额</th>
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
                  <td :class="row.granted ? 'grant' : 'muted'">{{ row.granted || '未读取' }}</td>
                  <td :class="row.used ? 'used' : 'muted'">{{ row.used || '未读取' }}</td>
                  <td :class="row.balance ? 'good' : 'muted'">{{ row.balance || '未读取' }}</td>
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
          <div class="bars" :class="{ compact: span === 30 }" role="list" aria-label="每日新增账号数">
            <div v-for="(day, index) in days" :key="day.date" role="listitem" class="day"
              :title="day.date + ' 新增 ' + day.count + ' 个'" :aria-label="day.date + ' 新增 ' + day.count + ' 个'">
              <i :style="{ height: day.count / peak * 100 + '%' }">
                <span v-if="span === 7 || (day.count === peak && day.count > 0)">{{ day.count }}</span>
              </i>
              <small v-if="span === 7 || [1, 10, 19, 28].includes(index)">{{ day.date.slice(5).replace('-', '/') }}</small>
            </div>
          </div>
        </section>
        <section class="panel expiry">
          <header><h3>有效期分布</h3><span class="muted">仅展示 7 天内即将到期的分布</span></header>
          <table aria-label="有效期分布">
            <thead><tr><th>到期时间</th><th>API Key</th><th>剩余额度</th></tr></thead>
            <tbody>
              <tr>
                <th scope="row">未来 7 天内</th>
                <td>{{ report.expiry.keys.week ?? 0 }}</td>
                <td>{{ report.expiry.credits.week ?? 0 }}</td>
              </tr>
            </tbody>
          </table>
        </section>
      </div>
      <footer>按本地账号记录统计，未读取的金额不计入合计。<span>北京时间 {{ report.as_of }}</span></footer>
    </template>
    <div v-else-if="loading" class="panel empty" role="status">正在汇总账号数据…</div>
  </div>
</template>

<style scoped>
.overview {
  --line: hsl(var(--border));
  --surface: hsl(var(--card));
  --faint: hsl(var(--muted) / .52);
  --soft: hsl(var(--muted-foreground));
  --blue: #3368c9;
  --green: #148055;
  --orange: #ad600d;
  --red: #bf4242;
  --purple: #7956c6;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  container-type: inline-size;
  gap: 20px;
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
.stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); padding-block: 22px; }
.stats > div { padding-inline: clamp(14px, 2.4cqw, 32px); overflow-wrap: anywhere; }
.stats > div + div { border-left: 1px solid var(--line); }
.stats > div > span { font-size: 13px; font-weight: 500; color: var(--soft); }
.stats strong { display: block; font-size: clamp(20px, 2.35cqw, 28px); font-weight: 600; line-height: 1.35; margin: 6px 0; letter-spacing: -.03em; }
.stats strong, .stats small span { white-space: pre-line; }
.stats em { font-weight: 400; font-size: 16px; font-style: normal; color: var(--soft); }
.stats small, p, footer, .muted { color: var(--soft); font-size: 12px; }
.stats b { margin-inline: 4px; }
.dot { background: currentColor; width: 7px; height: 7px; display: inline-block; margin: 0 5px 1px 0; border-radius: 50%; }
.good { color: var(--green); }
.used { color: var(--orange); }
.grant { color: var(--blue); }
.bad, .notice { color: var(--red); }
.notice button { margin-left: 12px; text-decoration: underline; }
header, footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
header { padding: 15px 20px; min-height: 66px; }
h3 { font-weight: 600; font-size: 16px; }
.switch { display: inline-flex; padding: 3px; border-radius: 9px; background: hsl(var(--muted)); }
.switch button { padding: 5px 13px; border-radius: 7px; color: var(--soft); font-size: 13px; line-height: 20px; }
.switch button:hover { color: inherit; }
.switch button[aria-pressed="true"] { color: inherit; background: var(--surface); font-weight: 500; box-shadow: 0 1px 4px rgb(0 0 0 / 10%); }
.scroll { overflow-x: auto; }
table { width: 100%; border-spacing: 0; border-collapse: separate; white-space: pre; }
th, td { padding: 13px clamp(10px, 1.8cqw, 24px); text-align: right; border-top: 1px solid var(--line); font-weight: 400; }
th:first-child { text-align: left; }
thead th { background: var(--faint); color: var(--soft); font-size: 12px; line-height: 20px; font-weight: 500; padding-block: 10px; }
tbody tr:not(.total):hover { background: var(--faint); }
.total th, .total td { font-weight: 600; background: var(--faint); }
.empty { padding: 40px; text-align: center; color: var(--soft); }
.tag { display: inline-block; font-size: 12px; font-weight: 500; border-radius: 6px; padding: 3px 9px; background: color-mix(in srgb, currentColor 9%, transparent); color: var(--soft); }
.plus { color: var(--blue); }
.pro { color: var(--purple); }
.team { color: var(--green); }
.ratio, .ratio i { display: inline-block; width: 46px; height: 5px; border-radius: 6px; background: hsl(var(--muted)); vertical-align: middle; text-align: left; margin-right: 6px; }
.ratio i { display: block; background: var(--blue); min-width: 2px; opacity: .8; }
.details { display: grid; grid-template-columns: 1.15fr 1fr; gap: 20px; }
.expiry table { font-size: 13px; }
.expiry td, .expiry th { padding-block: 7px; }
.trend { display: flex; flex-direction: column; }
.trend p { padding-inline: 20px; font-size: 13px; }
.trend strong { color: hsl(var(--foreground)); font-size: 17px; }
.bars {
  display: flex;
  flex: 1;
  min-height: 120px;
  margin: 40px 20px 44px;
  background: repeating-linear-gradient(to top, transparent 0, transparent calc(33.33% - 1px), var(--line) calc(33.33% - 1px), var(--line) 33.33%);
  border-bottom: 1px solid var(--line);
}
.day { flex: 1; display: flex; align-items: end; justify-content: center; position: relative; }
.day i { min-height: 2px; width: 54%; max-width: 40px; background: color-mix(in srgb, var(--blue) 66%, var(--surface)); border-radius: 4px 4px 0 0; font-style: normal; position: relative; }
.day:last-child i, .day:hover i { background: var(--blue); }
.day small, .day span { position: absolute; font-size: 11px; color: var(--soft); left: 50%; transform: translateX(-50%); }
.day small { top: calc(100% + 8px); }
.day span { bottom: calc(100% + 4px); }
.compact .day i { width: 70%; }
@container (max-width: 800px) {
  .ratio { display: none; }
  .details { grid-template-columns: minmax(0, 1fr); }
  .scroll th:first-child { position: sticky; left: 0; background: var(--surface); box-shadow: 1px 0 var(--line); }
  .compact .day span { display: none; }
}
@container (max-width: 670px) {
  .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); padding-block: 0; }
  .stats > div { padding-block: 14px; }
  .stats > div:nth-child(3) { border-left: 0; }
  .stats > div:nth-child(n+3) { border-top: 1px solid var(--line); }
  .stats strong { font-size: 18px; }
  .expiry header .muted { font-size: 11px; }
  .switch button { padding-inline: 9px; font-size: 12px; }
  header { padding-inline: 14px; }
  table { font-size: 13px; }
  .bars { margin-inline: 12px; }
  .day small { font-size: 10px; }
}
</style>
