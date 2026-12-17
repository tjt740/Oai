<template>
  <section v-if="task" class="login-progress" aria-label="协议登录进度">
    <div class="login-progress__title">
      <AccountIcon name="refresh" :size="22" :class="{ 'animate-spin': busy }" />
      <div><strong>协议登录</strong><span class="login-progress__status" :data-running="busy">{{ busy ? '运行中' : '已完成' }}</span>
        <p>已用 {{ elapsed }} · 共 {{ task.total }} 个账号</p></div>
    </div>
    <div class="login-progress__track">
      <div><span>已处理 <b>{{ task.completed }}</b> / {{ task.total }}</span><strong>{{ percent }}%</strong></div>
      <div class="login-progress__bar" role="progressbar" aria-label="登录进度" :aria-valuenow="task.completed" :aria-valuemax="task.total" :aria-valuemin="0">
        <i :style="{ width: task.success / task.total * 100 + '%' }" /><i :style="{ width: task.failed / task.total * 100 + '%' }" />
      </div>
      <small v-if="syncError" role="status">{{ syncError }}</small>
    </div>
    <div class="login-progress__counts">
      <button @click="$emit('view', 'success')">成功 <b class="login-success">{{ task.success }}</b></button>
      <button @click="$emit('view', 'failed')">失败 <b class="login-failed">{{ task.failed }}</b></button>
      <button @click="$emit('view', 'pending')">处理中 <b>{{ task.running }}</b> · 待处理 {{ task.pending }}</button>
    </div>
    <button v-if="!detail" class="login-progress__open" @click="$emit('view', 'all')">{{ busy ? '查看进度' : '查看结果' }} <AccountIcon name="next" :size="15" /></button>
  </section>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useBatchLoginStore } from '@/stores/batchLogin'
import AccountIcon from './AccountIcon.vue'
defineProps<{ detail?: boolean }>()
defineEmits<{ view: [filter: string] }>()
const { task, busy, now, syncError } = storeToRefs(useBatchLoginStore())
const percent = computed(() => Math.floor((task.value?.completed || 0) / (task.value?.total || 1) * 100))
const elapsed = computed(() => {
  const seconds = Math.max(0, Math.floor(((task.value?.finished_at || now.value / 1000) - (task.value?.created_at || now.value / 1000))))
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`
})
</script>
<style scoped>
.login-progress{display:flex;align-items:center;gap:24px;flex-wrap:wrap;margin:0 20px 16px;padding:16px 18px;border:1px solid color-mix(in srgb,#128b75 25%,hsl(var(--border)));border-radius:12px;background:linear-gradient(110deg,color-mix(in srgb,#128b75 7%,hsl(var(--card))),hsl(var(--card)));font-size:13px}
.login-progress__title{display:flex;align-items:center;gap:12px}
.login-progress__title>svg{color:#128b75;flex:none}
.login-progress__title p{margin:4px 0 0;color:hsl(var(--muted-foreground));font-size:12px}
.login-progress__status{margin-left:9px;border-radius:20px;padding:3px 8px;color:#3f79cc;background:#3f79cc12;font-size:12px}
.login-progress__status[data-running=true]{color:#128b75;background:#128b7512}
.login-progress__track{flex:1;min-width:140px}
.login-progress__track>div:first-child{display:flex;justify-content:space-between;gap:18px;margin-bottom:6px;color:hsl(var(--muted-foreground))}
.login-progress__track b{color:hsl(var(--foreground))}
.login-progress__track strong{color:#128b75}
.login-progress__bar{display:flex;overflow:hidden;height:6px;border-radius:6px;background:#128b7510}
.login-progress__bar i{background:#128b75;transition:width .3s}
.login-progress__bar i+i{background:#d85c6b}
.login-progress__track small{display:block;color:#b97a2b;margin-top:6px}
.login-progress__counts{display:flex;gap:14px;color:hsl(var(--muted-foreground));font-size:12px}
.login-progress__counts b{font-size:14px;margin-left:3px}
.login-progress__counts button:hover{text-decoration:underline}
.login-success{color:#128b75}.login-failed{color:#d85c6b}
.login-progress__open{display:flex;align-items:center;gap:7px;border:1px solid hsl(var(--border));border-radius:8px;padding:7px 12px;background:hsl(var(--card));white-space:nowrap}
@media(max-width:1100px){.login-progress{gap:14px}.login-progress__counts{order:4;width:100%;justify-content:flex-start}}
@media(max-width:640px){.login-progress{margin-inline:12px;padding:12px;gap:12px}.login-progress__title{flex:1}.login-progress__title>svg{display:none}.login-progress__track{order:3;flex-basis:100%}.login-progress__counts{justify-content:space-between;gap:7px}.login-progress__counts button{font-size:11px}}
@media(prefers-reduced-motion:reduce){.login-progress__bar i{transition:none}}
</style>
