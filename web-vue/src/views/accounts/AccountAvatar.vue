<template>
  <span aria-hidden="true" class="ac-avatar" :data-hue="hue">{{ initial }}</span>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ text: string }>()
const initial = computed(() => Array.from(props.text)[0]?.toUpperCase() || '·')
const hue = computed(() => props.text.charCodeAt(0) % 5)
</script>
