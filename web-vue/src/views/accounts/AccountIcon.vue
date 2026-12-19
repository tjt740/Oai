<template>
  <svg
    aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"
    :width="size" :height="size" class="shrink-0"
  >
    <path :d="paths[name]" />
  </svg>
</template>

<script setup lang="ts">
const paths = {
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4',
  calendar: 'M4 5h16v16H4zM8 3v4m8-4v4M4 10h16M8 14h1m3 0h1m3 0h1m-9 3h1m3 0h1',
  search: 'M17.5 10.5a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM16 16l5 5',
  list: 'M8 5h13M8 12h13M8 19h13M3 5h.6M3 12h.6M3 19h.6',
  split: 'M4 3.5h16a1 1 0 0 1 1 1v15a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1ZM10 4v16',
  cards: 'M3 4h4v15H3ZM10 4h4v10h-4ZM17 4h4v13h-4Z',
  columns: 'M3 6h9m4 0h5M3 12h3m4 0h11M3 18h11m4 0h3M12 4v4M10 10v4M14 16v4',
  eye: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  refresh: 'M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5M4 14a8 8 0 0 0 14 4l3-3m0 5v-5h-5',
  close: 'M6 6l12 12M6 18 18 6',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
  next: 'm9 6 6 6-6 6',
  previous: 'm15 6-6 6 6 6',
  up: 'm6 15 6-6 6 6',
  down: 'm6 9 6 6 6-6',
  sort: 'm7 9 5-5 5 5M7 15l5 5 5-5',
  asc: 'M12 20V4m-6 6 6-6 6 6',
  desc: 'M12 4v16m-6-6 6 6 6-6',
  folder: 'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z',
  link: 'm9 15 6-6M8 10l-2 2a4.25 4.25 0 0 0 6 6l2-2M16 14l2-2a4.25 4.25 0 0 0-6-6l-2 2',
  copy: 'M9 9h12v12H9zM5 15H3V3h12v2',
  edit: 'M12 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-6M9 15l1-4 9-9 3 3-9 9-4 1ZM16 5l3 3',
  receipt: 'M6 3h12v18l-3-2-3 2-3-2-3 2V3ZM9 8h6M9 12h6M9 16h3',
}
withDefaults(defineProps<{ name: keyof typeof paths; size?: number }>(), { size: 16 })
</script>
