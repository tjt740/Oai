import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { ipCountryLabel } from '../src/lib/ip-country/index.ts'

test('login IP display uses only bundled tables, one load per address family', async t => {
  const requests = []
  t.mock.method(globalThis, 'fetch', async url => {
    assert.equal(url.protocol, 'file:')
    requests.push(url.pathname.split('/').pop())
    return new Response(await readFile(url))
  })

  for (const invalid of ['', '61.9.10.256', '10.0.0.1:8888', '::bad::bad', 'bad.host']) {
    assert.equal(await ipCountryLabel(invalid), '')
  }
  assert.deepEqual(requests, [])
  for (const ip of ['61.9.10.178', '61.9.0.0', '61.9.127.255', '::ffff:61.9.10.178']) {
    assert.equal(await ipCountryLabel(ip), '🇵🇭 菲律宾')
  }
  assert.equal(await ipCountryLabel('61.9.128.0'), '🇦🇺 澳大利亚')
  assert.deepEqual(requests, ['ipv4.bin'])
  assert.equal(await ipCountryLabel('2001:200::'), '🇯🇵 日本')
  assert.equal(await ipCountryLabel('2001:0200:ffff:ffff:ffff:ffff:ffff:ffff'), '🇯🇵 日本')
  for (const ip of ['127.0.0.1','10.0.0.1','192.168.0.1', '255.255.255.255', '::1', 'fe80::1', '2001:db8::1']) {
    assert.equal(await ipCountryLabel(ip), '', ip)
  }
  assert.deepEqual(requests, ['ipv4.bin', 'ipv6.bin'])
})
