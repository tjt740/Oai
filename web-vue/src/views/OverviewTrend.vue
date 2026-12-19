<script setup lang="ts">
import { computed, ref } from 'vue'

const props = defineProps<{ days: { date: string; count: number }[] }>()
const active = ref<number>()
const peak = computed(() => Math.max(0, ...props.days.map(day => day.count)))
const peakIndex = computed(() => props.days.findIndex(day => day.count === peak.value))
const scale = computed(() => {
  // Keep the scale integral even on quiet days, with at most four intervals.
  const target = Math.max(1, peak.value / 4)
  const unit = 10 ** Math.floor(Math.log10(target))
  const step = Math.ceil(target / unit) * unit
  const intervals = Math.max(1, Math.ceil(peak.value / step))
  return { max: intervals * step, ticks: Array.from({ length: intervals + 1 }, (_, i) => i * step) }
})
const detail = computed(() => active.value == null ? null : props.days[active.value])
function move(event: KeyboardEvent, direction: number) {
  const button = event.currentTarget as HTMLButtonElement
  const next = direction > 0 ? button.nextElementSibling : button.previousElementSibling
  if (next instanceof HTMLButtonElement) next.focus()
}
</script>

<template>
  <div class="chart" :class="{ compact: days.length > 7 }" role="group" aria-label="每日新增账号数，单位为个，可用左右方向键查看明细"
    @mouseleave="active = undefined" @keydown.esc="active = undefined">
    <div class="axis" aria-hidden="true">
      <span>账号数（个）</span>
      <span v-for="tick in scale.ticks" :key="tick" :style="{ bottom: tick / scale.max * 100 + '%' }">{{ tick }}</span>
    </div>
    <div class="plot">
      <i v-for="tick in scale.ticks" :key="tick" class="grid-line" :style="{ bottom: tick / scale.max * 100 + '%' }" />
      <button v-for="(day, i) in days" :key="day.date" type="button" :tabindex="i === 0 ? 0 : -1"
        :aria-label="day.date + ' 新增 ' + day.count + ' 个账号'" :class="{ active: active === i }"
        @mouseenter="active = i" @focus="active = i" @click="active = i" @blur="active = undefined"
        @keydown.left.prevent="move($event, -1)" @keydown.right.prevent="move($event, 1)">
        <span class="bar" :style="{ height: day.count ? 'max(2px, ' + day.count / scale.max * 100 + '%)' : '0' }">
          <b v-if="days.length <= 7 || (peak && i === peakIndex)">{{ day.count }}</b>
        </span>
        <span v-if="days.length <= 7 || [0, 9, 19, 29].includes(i)" class="date">{{ day.date.slice(5).replace('-', '/') }}</span>
      </button>
      <div v-if="detail" class="tooltip" role="tooltip"
        :style="{ '--x': ((active ?? 0) + 0.5) / days.length * 100 + '%', bottom: detail.count / scale.max * 100 + '%' }">
        {{ detail.date }} · 新增 {{ detail.count }} 个
      </div>
    </div>
  </div>
</template>

<style scoped>
.chart { display: flex; gap: 10px; margin: 50px 20px 36px; height: 104px; color: var(--soft); font-size: 13px; }
.axis { position: relative; min-width: 2ch; display: grid; }
.axis span { grid-area: 1 / 1; text-align: right; position: relative; align-self: end; transform: translateY(50%); }
.axis span:first-child { position: absolute; white-space: nowrap; left: 0; bottom: calc(100% + 33px); }
.plot { display: flex; position: relative; flex: 1; min-width: 0; }
.grid-line { position: absolute; width: 100%; border-top: 1px solid var(--line); }
button { min-width: 0; flex: 1; position: relative; display: flex; align-items: flex-end; justify-content: center; }
button.active { background: color-mix(in srgb, var(--blue) 6%, transparent); }
.bar { position: relative; width: 54%; max-width: 38px; border-radius: 4px 4px 0 0; background: color-mix(in srgb, var(--blue) 70%, var(--surface)); }
.compact .bar { width: 70%; }
button:last-of-type .bar, button.active .bar { background: var(--blue); }
.date, b { position: absolute; left: 50%; transform: translateX(-50%); font-weight: 500; }
.date { top: calc(100% + 6px); }
b { bottom: calc(100% + 3px); }
.compact button:first-of-type .date { left: 0; transform: none; }
.compact button:last-of-type .date { left: auto; right: 0; transform: none; }
.tooltip {
  left: clamp(100px, var(--x), 100% - 100px);
  position: absolute; pointer-events: none; z-index: 1; transform: translateX(-50%); margin-bottom: 5px;
  background: hsl(var(--foreground)); color: var(--surface); border-radius: 6px; padding: 6px 10px;
  font-weight: 500; text-align: center; white-space: nowrap;
}
@container (max-width: 420px) {
  .chart { margin-inline: 12px; }
  .chart:not(.compact) button:nth-of-type(even) .date { display: none; }
}
</style>
