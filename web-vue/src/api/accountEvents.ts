import { apiClient, getAuthToken } from '@/api/client'

type AccountEventHandlers = {
  onOpen: () => void
  onChange: () => void
  onStatus: (connected: boolean) => void
}

/** Authenticated SSE with reconnect; EventSource cannot send our bearer token. */
export function connectAccountEvents(handlers: AccountEventHandlers) {
  let disposed = false
  let controller: AbortController | null = null
  let reconnectTimer: number | undefined

  function scheduleReconnect() {
    if (disposed || reconnectTimer !== undefined) return
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = undefined
      void connect()
    }, 2500)
  }

  function consume(block: string) {
    const event = block.split(/\r?\n/).find(line => line.startsWith('event:'))?.slice(6).trim()
    if (event === 'accounts') handlers.onChange()
  }

  async function connect() {
    if (disposed) return
    const token = getAuthToken()
    if (!token) {
      handlers.onStatus(false)
      scheduleReconnect()
      return
    }
    controller = new AbortController()
    try {
      const response = await fetch(apiClient.getUri({ url: '/api/accounts/events' }), {
        headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
        cache: 'no-store',
        signal: controller.signal,
      })
      if (!response.ok || !response.body) throw new Error(`Account event stream failed: ${response.status}`)
      handlers.onOpen()
      handlers.onStatus(true)
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      while (!disposed) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const blocks = buffer.split(/\r?\n\r?\n/)
        buffer = blocks.pop() || ''
        blocks.forEach(consume)
      }
    } catch {
      // Abort is expected when leaving the page; reconnect handles all other failures.
    } finally {
      handlers.onStatus(false)
      controller = null
      scheduleReconnect()
    }
  }

  void connect()
  return () => {
    disposed = true
    if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer)
    controller?.abort()
    handlers.onStatus(false)
  }
}
