const MINUTE = 60_000

// Round up so that a pending claim never appears to have zero time left.
export function claimCountdown(deadline: number | null, now: number) {
  if (deadline === null || !Number.isFinite(deadline)) return { text: '未核验', next: Infinity }
  if (deadline <= now) return { text: '已到可领时间', next: Infinity }

  const total = Math.ceil((deadline - now) / MINUTE)
  const days = Math.floor(total / 1440)
  const hours = Math.floor(total / 60) % 24
  const minutes = total % 60
  return {
    text: pad(days) + '天-' + pad(hours) + '时-' + pad(minutes) + '分',
    next: deadline - (total - 1) * MINUTE,
  }
}

function pad(n: number) {
  return String(n).padStart(2, '0')
}
