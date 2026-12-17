// Only the bundled range tables are fetched. IPs stay in the browser.
const sources = {
  4: new URL('./ipv4.bin', import.meta.url),
  6: new URL('./ipv6.bin', import.meta.url),
}
const tables = new Map<number, Promise<Uint8Array>>()
const regions = new Intl.DisplayNames('zh-CN', { type: 'region', fallback: 'none' })

function bytesForIp(input: string): Uint8Array | undefined {
  const ip = input.trim()
  if (!ip.includes(':')) {
    const octets = ip.split('.')
    if (octets.length !== 4 || octets.some(n => !/^(0|[1-9]\d{0,2})$/.test(n) || Number(n) > 255)) return
    return Uint8Array.from(octets.map(Number))
  }
  // Use the browser's IPv6 parser to validate and canonicalize compressed addresses.
  if (!/^[0-9a-f:.]+$/i.test(ip)) return
  let canonical: string
  try {
    canonical = new URL('http://[' + ip + ']/').hostname.slice(1, -1)
  } catch {
    return
  }
  const [left, right] = canonical.split('::')
  const head = left ? left.split(':') : []
  const tail = right ? right.split(':') : []
  const groups = [...head, ...Array(8 - head.length - tail.length).fill('0'), ...tail]
  const bytes = new Uint8Array(16)
  const view = new DataView(bytes.buffer)
  groups.forEach((part, i) => view.setUint16(i * 2, parseInt(part, 16)))
  if (canonical.startsWith('::ffff:') && head.length === 0 && tail.length === 3) return bytes.slice(12)
  return bytes
}

async function loadTable(version: 4 | 6) {
  const response = await fetch(sources[version])
  if (!response.ok || !response.body) throw new Error('归属地数据加载失败')
  const decoded = response.body.pipeThrough(new DecompressionStream('gzip'))
  return new Uint8Array(await new Response(decoded).arrayBuffer())
}

// Records are sorted by start address, followed by a two-byte country code.
function findRegion(table: Uint8Array, ip: Uint8Array): string {
  const stride = ip.length + 2
  let low = 0
  let high = table.length / stride
  while (low < high) {
    const mid = Math.floor((low + high) / 2)
    const offset = mid * stride
    let i = 0
    while (i < ip.length && ip[i] === table[offset + i]) i++
    if (i === ip.length || ip[i] > table[offset + i]) low = mid + 1
    else high = mid
  }
  const end = low * stride
  return String.fromCharCode(table[end - 2], table[end - 1])
}

export async function ipCountryLabel(input: string): Promise<string> {
  const ip = bytesForIp(input)
  if (!ip) return ''
  const version = ip.length === 4 ? 4 : 6
  let table = tables.get(version)
  if (!table) {
    table = loadTable(version).catch(error => {
      tables.delete(version)
      throw error
    })
    tables.set(version, table)
  }
  const code = findRegion(await table, ip)
  if (!/^[A-Z]{2}$/.test(code) || code === 'ZZ') return ''
  const name = regions.of(code)
  if (!name) return ''
  const flag = String.fromCodePoint(0x1f1e6 + code.charCodeAt(0) - 65, 0x1f1e6 + code.charCodeAt(1) - 65)
  return flag + ' ' + name
}
