<template>
  <span v-if="ip" class="ac-api-secondary block" :title="label">{{ label || '—' }}</span>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { ipCountryLabel } from '@/lib/ip-country'

const props = defineProps<{ ip?: string }>()
const label = ref('')

watch(() => props.ip, async (ip, _, onCleanup) => {
  label.value = ''
  if (!ip) return
  let active = true
  onCleanup(() => { active = false })
  const country = await ipCountryLabel(ip).catch(() => '')
  if (active) label.value = country
}, { immediate: true })
</script>
