<template>
  <section class="login-accounts" aria-label="本批账号详情">
    <div class="login-accounts__tools">
      <strong>本批账号详情</strong>
      <button type="button" :aria-pressed="filter === 'all'" @click="$emit('update:filter', 'all')">全部 {{ task.total }}</button>
      <span v-if="filter !== 'all'" role="status">{{ labels[filter] }} {{ matched.length }} 个</span>
      <div class="login-accounts__pages">
        <span>{{ page }} / {{ pages }}</span>
        <button type="button" :disabled="page <= 1" aria-label="上一页账号" @click="page--"><AccountIcon name="previous" /></button>
        <button type="button" :disabled="page >= pages" aria-label="下一页账号" @click="page++"><AccountIcon name="next" /></button>
      </div>
    </div>
    <div class="login-accounts__table">
      <div class="login-accounts__heading login-accounts__row" aria-hidden="true">
        <span>账号</span><span>状态</span><span>耗时</span><span />
      </div>
      <template v-for="item in visible" :key="item.index">
        <button type="button" class="login-accounts__row" :data-tone="tones[item.state]"
          :aria-expanded="selected === item.index" @click="selected = selected === item.index ? null : item.index">
          <span class="login-accounts__email"><small>{{ item.index + 1 }}</small>{{ item.email }}</span>
          <span class="login-accounts__state"><i :class="{ 'is-running': item.state === 'running' }" />{{ labels[item.state] }}</span>
          <span class="login-accounts__duration">{{ duration(item.result?.duration_ms) }}</span>
          <AccountIcon :name="selected === item.index ? 'up' : 'down'" :size="14" />
        </button>
        <div v-if="selected === item.index" class="login-accounts__detail" role="region" :aria-label="item.email + ' 的详情'">
          <dl>
            <div><dt>名单位置</dt><dd>第 {{ item.index + 1 }} 行</dd></div>
            <div><dt>账号套餐</dt><dd>{{ item.result?.plan || '尚未返回' }}</dd></div>
            <div><dt>出口 IP</dt><dd>{{ item.result?.login_ip || '未记录' }}</dd></div>
            <div><dt>导入情况</dt><dd>{{ item.result?.imported ? '已导入' : item.state === 'success' ? '登录成功，待导入' : item.state === 'failed' ? '未导入' : '等待结果' }}</dd></div>
          </dl>
          <p v-if="item.state === 'failed'" class="login-accounts__error">{{ hideLinks(item.result?.error || '登录失败，未返回具体原因') }}</p>
          <p v-else-if="item.state === 'running'">正在处理，等待服务器返回结果。</p>
          <p v-else-if="item.state === 'pending'">等待处理，当前排队第 {{ queuePosition(item.index) }} 位。</p>
          <p v-else>登录已完成，可在账号管理查看已导入的账号资料。</p>
        </div>
      </template>
      <p v-if="!matched.length" class="login-accounts__empty">当前没有{{ labels[filter] || '匹配' }}的账号</p>
    </div>
  </section>
</template>
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { LoginTask } from '@/stores/batchLogin'
import { hideLinks } from '@/lib/proxyDisplay'
import AccountIcon from './AccountIcon.vue'
type Filter = 'all' | LoginTask['items'][number]['state']
const props = defineProps<{ task: LoginTask; filter: Filter }>()
defineEmits<{ 'update:filter': [filter: Filter] }>()
const labels = { all: '全部', pending: '等待中', running: '处理中', success: '成功', failed: '失败' }
const tones = { pending: 'disabled', running: 'running', success: 'normal', failed: 'abnormal' }
const page = ref(1)
const selected = ref<number | null>(null)
const matched = computed(() => props.task.items.filter(item => props.filter === 'all' || item.state === props.filter))
const pages = computed(() => Math.max(1, Math.ceil(matched.value.length / 5)))
const visible = computed(() => matched.value.slice((page.value - 1) * 5, page.value * 5))
watch(() => [props.task.id, props.filter], () => { page.value = 1; selected.value = null })
watch(pages, value => { page.value = Math.min(page.value, value) })
watch(page, () => { selected.value = null })
function queuePosition(index: number) {
  return props.task.items.filter(item => item.index <= index && item.state === 'pending').length
}
function duration(value?: number) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return (Math.max(0, value) / 1000).toFixed(1) + ' 秒'
}
</script>
<style scoped>
.login-accounts { color:var(--ink); font-size:13px; margin-top:8px }
.login-accounts__tools,.login-accounts__pages { display:flex; align-items:center; gap:10px }
.login-accounts__tools { min-height:46px; flex-wrap:wrap; gap:8px }
.login-accounts__tools>strong { font-size:13px; margin-right:4px }
.login-accounts__tools>span,.login-accounts__pages { font-size:12px; color:var(--hint) }
.login-accounts__pages { margin-left:auto; gap:6px }
.login-accounts__pages button { width:28px; min-height:28px; border:1px solid var(--line); border-radius:6px }
.login-accounts__tools>button { padding:4px 8px; border-radius:6px; font-size:12px }
.login-accounts__tools>button[aria-pressed=true] { background:hsl(var(--card)); color:var(--accent); font-weight:600 }
.login-accounts__table { border:1px solid var(--line); border-radius:10px; overflow:hidden; background:hsl(var(--card)) }
.login-accounts__row { display:grid !important; grid-template-columns:minmax(0,1fr) 94px 72px 16px; align-items:center; gap:12px !important; width:100%; text-align:left; min-height:50px !important; padding:8px 14px !important; border-radius:0 !important }
button.login-accounts__row { border-top:1px solid var(--line); white-space:normal !important }
button.login-accounts__row:hover,button.login-accounts__row[aria-expanded=true] { background:var(--wash) !important }
.login-accounts__heading { min-height:34px !important; font-size:12px; color:var(--hint); background:var(--wash) }
.login-accounts__email { display:flex; gap:10px; align-items:center; overflow-wrap:anywhere; min-width:0 }
.login-accounts__email small { color:var(--hint); font-size:11px; min-width:13px; flex:none }
.login-accounts__state { display:inline-flex; align-items:center; gap:5px; color:var(--tone); font-size:12px; white-space:nowrap }
.login-accounts__state i { width:6px; height:6px; border-radius:50%; background:var(--tone) }
.login-accounts__duration { font-size:12px; text-align:right; color:var(--hint); white-space:nowrap }
.login-accounts__detail { padding:13px 14px; background:color-mix(in srgb,var(--selected) 45%,hsl(var(--card))); border-top:1px solid var(--line) }
.login-accounts__detail dl { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin:0 }
.login-accounts__detail dt { color:var(--hint); font-size:11px }
.login-accounts__detail dd { margin:4px 0 0; font-size:12px; overflow-wrap:anywhere }
.login-accounts__detail p { font-size:12px; margin:12px 0 0; color:var(--hint); white-space:pre-wrap; overflow-wrap:anywhere }
.login-accounts__detail p.login-accounts__error { color:var(--abnormal) }
.login-accounts__empty { color:var(--hint); padding:25px; text-align:center }
.login-accounts [data-tone=running] { --tone:var(--blue) }
@container(max-width:550px) {
 .login-accounts__row { grid-template-columns:minmax(0,1fr) 63px 48px 14px; gap:6px !important; padding:8px !important }
 .login-accounts__email { font-size:12px; gap:5px }
 .login-accounts__state,.login-accounts__duration { font-size:11px }
 .login-accounts__detail dl { grid-template-columns:repeat(2,minmax(0,1fr)) }
}
@container(max-width:360px) {
 .login-accounts__email small { display:none }
 .login-accounts__tools>strong { flex-basis:100% }
 .login-accounts__row { grid-template-columns:minmax(0,1fr) 56px 40px 12px; gap:4px !important }
}
</style>
