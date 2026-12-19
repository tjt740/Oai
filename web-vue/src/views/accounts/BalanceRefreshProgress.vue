<template>
  <section v-if="task || syncError" class="balance-progress" aria-label="余额刷新进度">
    <template v-if="task">
      <div class="balance-progress__head">
        <strong>{{ task.done ? '余额刷新完成' : '正在查询账号余额和用量' }}</strong>
        <span>{{ task.processed }} / {{ task.total }}</span>
        <span class="balance-progress__success">成功 {{ task.success }}</span>
        <span :class="{ 'balance-progress__error': task.failed }">失败 {{ task.failed }}</span>
        <span v-if="!task.done" class="balance-progress__hint">可切换页面，任务会继续运行</span>
      </div>
      <progress :value="task.processed" :max="task.total" aria-label="余额刷新进度" />
      <details v-if="task.errors.length">
        <summary v-if="task.errors.length === task.failed">查看全部 {{ task.failed }} 条失败详情</summary>
        <summary v-else>查看失败详情（仅保留 {{ task.errors.length }} / {{ task.failed }} 条）</summary>
        <ol tabindex="0" aria-label="余额刷新失败详情">
          <li v-for="(item, index) in task.errors" :key="index">
            <b>{{ item.email }}</b> · {{ hideLinks(item.error) }}
          </li>
        </ol>
      </details>
    </template>
    <p v-if="syncError" role="status" class="balance-progress__error">{{ syncError }}</p>
  </section>
</template>
<script setup lang="ts">
import { onMounted, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useBalanceRefreshStore } from '@/stores/balanceRefresh'
import { hideLinks } from '@/lib/proxyDisplay'
const emit = defineEmits<{ updated: [] }>()
const store = useBalanceRefreshStore()
const { task, syncError } = storeToRefs(store)
onMounted(() => void store.sync())
watch(() => task.value ? task.value.id + ':' + task.value.processed + ':' + task.value.done : '', value => {
  if (value) emit('updated')
})
</script>
<style scoped>
.balance-progress{margin:0 20px 16px;padding:14px 16px;border:1px solid hsl(var(--border));border-radius:10px;background:hsl(var(--muted)/.22);font-size:14px}
.balance-progress__head{display:flex;align-items:center;flex-wrap:wrap;gap:8px 16px;color:hsl(var(--muted-foreground))}
.balance-progress strong{color:hsl(var(--foreground));font-weight:600}
.balance-progress__success{color:#15836c}.balance-progress__error{color:#c45454}.balance-progress__hint{margin-left:auto}
.balance-progress progress{display:block;width:100%;height:6px;margin-top:12px;appearance:none;border:0;border-radius:6px;overflow:hidden;background:hsl(var(--border));}
.balance-progress progress::-webkit-progress-bar{background:hsl(var(--border));border-radius:6px}
.balance-progress progress::-webkit-progress-value{background:#15836c;border-radius:6px}
.balance-progress progress::-moz-progress-bar{background:#15836c;border-radius:6px}
.balance-progress details{margin-top:10px;color:hsl(var(--muted-foreground))}.balance-progress summary{cursor:pointer}
.balance-progress ol{margin-top:8px;padding-left:3em;list-style:decimal;max-height:min(40vh,360px);overflow:auto;overflow-wrap:anywhere}
.balance-progress li{padding:4px 0}.balance-progress b{color:hsl(var(--foreground))}
@media(max-width:640px){.balance-progress{margin-inline:12px}.balance-progress__hint{width:100%;margin-left:0}}
</style>
