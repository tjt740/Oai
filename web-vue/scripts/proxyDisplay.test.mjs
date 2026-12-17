import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canRememberProxy, hideLinks, proxyDisplayUrl, SOCKS5_PLACEHOLDER } from '../src/lib/proxyDisplay.ts'

test('proxy previews omit credentials, including encoded passwords and IPv6 endpoints', () => {
  assert.equal(proxyDisplayUrl(SOCKS5_PLACEHOLDER), 'socks5://127.0.0.1:1080')
  assert.equal(proxyDisplayUrl('socks5h://user:p%40ss@[2001:db8::1]:1080'), 'socks5h://[2001:db8::1]:1080')
  assert.equal(proxyDisplayUrl('http://user@proxy.test:8080/'), 'http://proxy.test:8080')
  assert.equal(proxyDisplayUrl(' '), '')
})

test('malformed addresses and URLs with extra data are never echoed or remembered', () => {
  for (const value of [
    'socks5://u:private@proxy.test:bad',
    'u:private@proxy.test',
    'https://proxy.test/private/..',
    'http://proxy.test?key=private',
    'socks5://u:private#fragment@proxy.test:1080',
  ]) {
    assert.equal(proxyDisplayUrl(value), '自定义代理')
    assert.equal(canRememberProxy(value), false)
  }
})

test('only plain proxy preferences can be stored', () => {
  assert.equal(canRememberProxy(SOCKS5_PLACEHOLDER), false)
  assert.equal(canRememberProxy('https://user@proxy.test'), false)
  assert.equal(canRememberProxy(''), false)
  assert.equal(canRememberProxy('socks5://proxy.test:1080'), true)
  assert.equal(canRememberProxy('http://127.0.0.1:8080/'), true)
})

test('error messages do not repeat proxy or mailbox URLs', () => {
  assert.equal(hideLinks('Error SOCKS5h://u:p@proxy.test:1080 https://mail.test/?id=private'),
    'Error [链接已隐藏] [链接已隐藏]')
})
