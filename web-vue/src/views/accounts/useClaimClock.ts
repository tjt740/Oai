import {
  onActivated, onBeforeUnmount, onDeactivated, onMounted, provide,
  type InjectionKey, type ObjectDirective,
} from 'vue'
import { claimCountdown } from './claimCountdown'

type Countdown = ObjectDirective<HTMLElement, number | null>
export const claimClockKey: InjectionKey<Countdown> = Symbol('claimClock')

// One timer per table. The directive owns the button's text only, so clock
// ticks never invalidate account rows or the rest of their computed values.
export function provideClaimClock() {
  const deadlines = new WeakMap<Element, number>()
  const visible = new Set<Element>()
  let timer: number | undefined
  let active = true

  function stop() {
    window.clearTimeout(timer)
    timer = undefined
  }

  function refresh() {
    stop()
    if (!active || document.hidden) return
    const now = Date.now()
    let next = Infinity
    for (const el of visible) {
      const deadline = deadlines.get(el)
      if (deadline === undefined) continue
      const tick = claimCountdown(deadline, now)
      if (el.textContent !== tick.text) el.textContent = tick.text
      if (tick.next === Infinity) remove(el)
      else next = Math.min(next, tick.next)
    }
    if (next !== Infinity) timer = window.setTimeout(refresh, Math.max(1, next - Date.now()))
  }

  const observer = new IntersectionObserver(entries => {
    for (const { target, isIntersecting } of entries) {
      if (isIntersecting && deadlines.has(target)) visible.add(target)
      else visible.delete(target)
    }
    refresh()
  })

  function remove(el: Element) {
    if (!deadlines.delete(el)) return
    observer.unobserve(el)
    visible.delete(el)
    if (!visible.size) stop()
  }

  function bind(el: HTMLElement, deadline: number | null) {
    remove(el)
    const tick = claimCountdown(deadline, Date.now())
    el.textContent = tick.text
    if (deadline !== null && tick.next !== Infinity) {
      deadlines.set(el, deadline)
      observer.observe(el)
    }
  }

  provide(claimClockKey, {
    mounted(el, { value }) { bind(el, value) },
    updated(el, { value, oldValue }) {
      if (value !== oldValue) bind(el, value)
    },
    beforeUnmount: remove,
  })

  onMounted(() => document.addEventListener('visibilitychange', refresh))
  onDeactivated(() => { active = false; stop() })
  onActivated(() => { active = true; refresh() })
  onBeforeUnmount(() => {
    stop()
    observer.disconnect()
    visible.clear()
    document.removeEventListener('visibilitychange', refresh)
  })
}
