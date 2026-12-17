<template>
  <div v-if="rows.length <= 100" class="ac-table-wrap" tabindex="0" role="region" aria-label="筛选结果">
    <template v-for="row in rows" :key="row.id">
      <slot :row="row" />
    </template>
  </div>
  <DynamicScroller v-else v-slot="{ item, active, index }" class="ac-table-wrap" tabindex="0" role="region" aria-label="筛选结果"
    :items="rows" key-field="id" :min-item-size="72">
    <DynamicScrollerItem :item="item" :active="active" :data-index="index" :class="{ 'profile-divider': index }">
      <slot :row="item" />
    </DynamicScrollerItem>
  </DynamicScroller>
</template>

<script setup lang="ts">
import { DynamicScroller, DynamicScrollerItem } from 'vue-virtual-scroller'
import 'vue-virtual-scroller/index.css'
import type { ProfileRow } from '@/api/accountData'

defineProps<{ rows: ProfileRow[] }>()
defineSlots<{ default(props: { row: ProfileRow }): unknown }>()
</script>

<style scoped>
.ac-table-wrap { max-height: clamp(340px, calc(100dvh - 450px), 780px); }
.profile-divider { border-top: 1px solid var(--line); }
@container (max-width: 620px) {
  .ac-table-wrap { max-height: 62dvh; overscroll-behavior: auto; }
}
</style>
