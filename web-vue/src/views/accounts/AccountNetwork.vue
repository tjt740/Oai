<template>
  <div class="ac-network" :class="{ 'ac-network-compact': compact }">
    <span v-if="item.login_ip" :title="networkTitle">{{ compact ? '登录 IP ' : '' }}{{ item.login_ip }}</span>
    <span v-else class="ac-unknown" title="可在编辑账号时补录登录 IP">{{ compact ? '登录 IP 未记录' : '未记录' }}</span>
    <IpCountry :ip="item.login_ip" />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { Account } from '@/api/accounts'
import IpCountry from './IpCountry.vue'

const props = defineProps<{ item: Account; compact?: boolean }>()
const networkTitle = computed(() => {
  const { login_ip, login_ip_source, login_network_at } = props.item
  const note = login_ip_source === 'login_proxy_probe' ? '轮换代理的地址可能随请求变化。' : ''
  return [login_ip, login_network_at, note].filter(Boolean).join('\n')
})
</script>
