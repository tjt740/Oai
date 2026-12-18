<template>
  <div class="batch-login batch-login--c">
    <p v-if="loginBusy && !task" class="creating-status" role="status">
      <span class="spinner" aria-hidden="true" />正在创建登录任务…
    </p>

    <section v-if="task" class="task-view" aria-label="本批登录进度">
      <div class="task-view__heading">
        <div>
          <span class="task-state" :data-running="loginBusy">{{ loginBusy ? '正在处理' : '处理完成' }}</span>
          <h2>{{ loginBusy ? '正在登录并分配 IP' : '本批账号已处理完成' }}</h2>
          <p>共 {{ task.total }} 个账号 · 已用 {{ taskElapsed }}</p>
        </div>
        <strong>{{ taskPercent }}<small>%</small></strong>
      </div>

      <div class="task-progress">
        <div class="task-progress__labels">
          <span>本批进度</span>
          <span>已处理 {{ task.completed }} / {{ task.total }}</span>
        </div>
        <div class="task-progress__track" role="progressbar" aria-label="本批登录进度"
          :aria-valuenow="task.completed" :aria-valuemax="task.total" :aria-valuemin="0">
          <span :style="{ width: `${taskPercent}%` }" />
        </div>
        <p v-if="loginBusy">正在处理 {{ task.running }} 个，等待处理 {{ task.pending }} 个。可以关闭抽屉，任务会继续运行。</p>
        <p v-else>账号资料请到账号管理中查看。</p>
      </div>

      <div class="import-state" :data-state="autoImportState">
        <span class="import-state__icon" aria-hidden="true">
          <span v-if="autoImportState === 'running'" class="spinner" />
          <template v-else-if="autoImportState === 'done'">✓</template>
          <template v-else-if="autoImportState === 'error'">!</template>
          <template v-else>→</template>
        </span>
        <div>
          <strong>{{ autoImportTitle }}</strong>
          <p>{{ autoImportSummary || '登录完成后自动导入，无需逐条操作。' }}</p>
        </div>
        <Button v-if="autoImportState === 'error'" size="sm" variant="outline"
          :disabled="importBusy || !pendingImports.length" @click="retryAutoImport">重试导入</Button>
      </div>
      <div class="task-actions">
        <Button variant="outline" :disabled="loginBusy || importBusy" @click="continueInput">继续录入</Button>
      </div>
      <p v-if="syncError" class="sync-error" role="status">{{ syncError }}</p>
    </section>

    <div v-else-if="!loginBusy" class="login-workspace">
      <PagePanel class="workspace-section account-section">
        <div class="section-heading">
          <div>
            <h2>粘贴账号</h2>
          </div>
          <span>{{ parsed.accounts.length ? `已识别 ${parsed.accounts.length} 个` : '每行一个，最多 500 个' }}</span>
        </div>
        <textarea id="batch-login-input" ref="batchInput" v-model="input" spellcheck="false" autocomplete="off"
          autocapitalize="off" class="batch-textarea" :disabled="loginBusy"
          placeholder="user@example.com----密码" aria-label="账号信息" />
        <details class="format-help">
          <summary>支持的账号格式</summary>
          <p>支持密码、TOTP、收码 API、Hotmail 自动收码和代理。字段可用 ----、竖线、Tab、冒号或逗号分隔，也可以粘贴 JSON 数组。</p>
          <p>Hotmail：邮箱----密码----client_id----refresh_token（密码可留空，收码凭据必须完整）</p>
        </details>
        <ul v-if="parsed.errors.length" class="input-errors" role="alert">
          <li v-for="message in parsed.errors" :key="message">{{ message }}</li>
        </ul>
      </PagePanel>

      <PagePanel class="workspace-section settings-section">
        <div class="section-heading">
          <div>
            <h2>登录设置</h2>
          </div>
        </div>
        <div class="settings-grid">
          <label class="proxy-setting">
            <span class="field-label">统一代理 <small>可选 · 单个账号的设置优先</small></span>
            <span class="private-field-wrap">
              <input v-model="proxy" type="text" class="batch-input private-field font-mono"
                :placeholder="SOCKS5_PLACEHOLDER" autocomplete="off" autocapitalize="off"
                spellcheck="false" :disabled="loginBusy">
              <span v-if="proxy" aria-hidden="true" class="private-preview font-mono">{{ proxyDisplayUrl(proxy) }}</span>
            </span>
          </label>
          <label class="concurrency-setting">
            <span class="field-label">并发数
              <details class="concurrency-help">
                <summary aria-label="查看并发数说明" title="并发数说明">?</summary>
                <p>表示同时登录的账号数量。比如 500 个账号、并发 5，会分 100 批处理；数值越大通常越快，但更占网络资源，也更容易触发上游限制。不确定时保持默认 5。</p>
              </details>
            </span>
            <input v-model.number="concurrency" type="number" min="1" max="30" class="batch-input"
              aria-label="并发数" :disabled="loginBusy">
          </label>
          <label class="duplicate-setting">
            <span class="field-label">已有账号</span>
            <select v-model="duplicateMode" class="batch-input" aria-label="重复账号处理方式">
              <option value="skip">跳过</option>
              <option value="overwrite">覆盖</option>
            </select>
          </label>
        </div>
      </PagePanel>

      <details v-if="parsed.accounts.length" class="workspace-section proxy-section">
        <summary>
          <span><b>单独代理</b><small>留空则跟随统一代理</small></span>
          <span class="account-count">{{ parsed.accounts.length }} 个账号</span>
        </summary>
        <div class="proxy-toolbar">
          <Button size="xs" variant="outline" :disabled="loginBusy || !hasAccountProxyInput"
            @click="clearAccountProxies">清空自定义代理</Button>
          <Button size="xs" variant="outline" title="把当前统一代理复制到每个账号，并保存用于本次登录"
            :disabled="loginBusy" @click="applyUnifiedProxyToAll">统一代理应用到全部</Button>
        </div>
        <ul class="account-proxy-list">
          <li v-for="(account, index) in parsed.accounts" :key="accountKey(index, account)">
            <div class="account-identity">
              <span class="account-index">{{ String(index + 1).padStart(2, '0') }}</span>
              <div><p>{{ account.email }}</p><small>{{ verificationSummary(account) }}</small></div>
            </div>
            <div class="account-proxy-editor">
              <div>
                <input :value="accountProxyDraft(index, account)" type="text" class="batch-input font-mono"
                  :placeholder="proxy.trim() ? '留空使用统一代理' : SOCKS5_PLACEHOLDER"
                  :aria-label="`第 ${index + 1} 个账号的单独代理`" autocomplete="off" autocapitalize="off"
                  spellcheck="false" :disabled="loginBusy" @input="updateAccountProxy(index, account, $event)">
                <Button size="xs" variant="outline" :disabled="loginBusy || !accountProxyChanged(index, account)"
                  @click="saveAccountProxy(index, account)">保存</Button>
              </div>
              <p v-if="accountProxyErrors[accountKey(index, account)]" role="alert">
                {{ accountProxyErrors[accountKey(index, account)] }}
              </p>
            </div>
          </li>
        </ul>
      </details>

      <div class="workspace-section submit-section">
        <div>
          <strong>开始登录并自动导入</strong>
          <p>完成后到账号管理查看账号、API Key 和余额。</p>
        </div>
        <Button size="lg" :disabled="loginBusy || importBusy || !parsed.accounts.length || !!parsed.errors.length"
          @click="startLogin">开始登录</Button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, toRefs, watch } from 'vue'
import { Button } from 'nanocat-ui'
import PagePanel from '@/components/ai/PagePanel.vue'
import { storeToRefs } from 'pinia'
import { useBatchLoginStore, type LoginResult } from '@/stores/batchLogin'
import { accountsApi } from '@/api/accounts'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { canRememberProxy, hideLinks, isProxyUrl, proxyDisplayUrl, SOCKS5_PLACEHOLDER } from '@/lib/proxyDisplay'

interface LoginAccount {
  email: string
  password: string
  totp_secret: string
  otp_url: string
  client_id: string
  refresh_token: string
  proxy: string
}

interface ParsedInput {
  accounts: LoginAccount[]
  errors: string[]
}

defineOptions({ name: 'BatchLogin' })
const emit = defineEmits<{ imported: [] }>()
const toast = useToast()
const loginTask = useBatchLoginStore()
const proxyStorageKey = 'batch-login.proxy'
const { input, proxy, concurrency, accountProxyOverrides, accountProxyDrafts, accountProxyErrors } = toRefs(loginTask.draft)
const { task, busy: loginBusy, importBusy, results, syncError, now } = storeToRefs(loginTask)
const duplicateMode = ref<'skip' | 'overwrite'>('overwrite')
const batchInput = ref<HTMLTextAreaElement>()

const taskPercent = computed(() => Math.min(100, Math.floor((task.value?.completed || 0) / (task.value?.total || 1) * 100)))
const taskElapsed = computed(() => {
  const seconds = Math.max(0, Math.floor(((task.value?.finished_at || now.value / 1000) - (task.value?.created_at || now.value / 1000))))
  return seconds >= 60 ? `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒` : `${seconds} 秒`
})
const autoImportState = ref<'idle' | 'running' | 'done' | 'error'>('idle')
const autoImportSummary = ref('')
const autoImportTasks = new Set<string>()
const autoImportTitle = computed(() => ({
  idle: loginBusy.value ? '等待自动导入' : '准备导入',
  running: '正在自动导入账号管理',
  done: '自动导入已完成',
  error: '自动导入未完成',
}[autoImportState.value]))

function verificationSummary(account: LoginAccount) {
  const hasHotmail = Boolean(account.client_id.trim() && account.refresh_token.trim())
  return [account.password && '密码', account.totp_secret && 'TOTP', account.otp_url && '收码 API', hasHotmail && 'Hotmail 收码']
    .filter(Boolean).join(' · ')
}

function emptyAccount(): LoginAccount {
  return { email: '', password: '', totp_secret: '', otp_url: '', client_id: '', refresh_token: '', proxy: '' }
}

function accountCredentialError(account: LoginAccount) {
  const hasClientID = Boolean(account.client_id.trim())
  const hasRefreshToken = Boolean(account.refresh_token.trim())
  if (hasClientID !== hasRefreshToken) return 'client_id 和 refresh_token 必须同时提供'
  if (!account.password.trim() && !account.otp_url.trim() && !(hasClientID && hasRefreshToken)) {
    return '至少需要密码、收码 API 或完整的 Hotmail 收码凭据'
  }
  return ''
}

function classifyToken(token: string, account: LoginAccount) {
  const value = token.trim()
  if (!value) return
  if (!account.email && value.includes('@') && !value.includes('://')) {
    account.email = value
    return
  }
  if (/^(https?|socks5h?):\/\//i.test(value)) {
    let isProxy = /^socks5h?:\/\//i.test(value)
    if (!isProxy) {
      try {
        const parsed = new URL(value)
        isProxy = Boolean(parsed.port) && !parsed.search && !parsed.hash
          && (!parsed.pathname || parsed.pathname === '/')
      }
      catch { isProxy = false }
    }
    if (isProxy && !account.proxy) {
      account.proxy = value
      return
    }
    if (!account.otp_url) {
      account.otp_url = value
      return
    }
    if (!account.proxy) account.proxy = value
    return
  }
  if (!account.client_id && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(value)) {
    account.client_id = value
    return
  }
  if (!account.refresh_token && value.startsWith('M.') && value.length >= 40) {
    account.refresh_token = value
    return
  }
  if (!account.totp_secret && /^[A-Za-z2-7]{16,}={0,8}$/.test(value) && !value.includes('@')) {
    account.totp_secret = value.toUpperCase()
    return
  }
  if (!account.password) {
    account.password = value
    return
  }
  if (!account.proxy && isProxyUrl(value)) account.proxy = value
}

function parseLine(line: string): LoginAccount {
  const account = emptyAccount()
  let parts: string[]
  if (line.includes('----')) parts = line.split('----')
  else if (line.includes('|')) parts = line.split('|')
  else if (line.includes('\t')) parts = line.split('\t')
  else if (!line.includes('://') && line.includes(':')) parts = line.split(':')
  else if (line.includes(',')) parts = line.split(',')
  else parts = line.split(/\s+/)
  parts.forEach(part => classifyToken(part, account))
  return account
}

function parseInput(rawInput: string): ParsedInput {
  const raw = rawInput.trim()
  if (!raw) return { accounts: [], errors: [] }
  if (raw.startsWith('[')) {
    try {
      const data: unknown = JSON.parse(raw)
      if (!Array.isArray(data)) return { accounts: [], errors: ['JSON 顶层必须是账号数组'] }
      const accounts = data.map((item) => {
        const value = item && typeof item === 'object' ? item as Record<string, unknown> : {}
        return {
          email: String(value.email || '').trim(),
          password: String(value.password || ''),
          totp_secret: String(value.totp_secret || ''),
          otp_url: String(value.otp_url || ''),
          client_id: String(value.client_id || '').trim(),
          refresh_token: String(value.refresh_token || '').trim(),
          proxy: String(value.proxy || ''),
        }
      })
      const errors = accounts.flatMap((account, index) => {
        if (!account.email) return [`第 ${index + 1} 个账号缺少邮箱`]
        const credentialError = accountCredentialError(account)
        return credentialError ? [`${account.email} ${credentialError}`] : []
      })
      return { accounts: errors.length ? [] : accounts, errors }
    }
    catch { return { accounts: [], errors: ['JSON 格式不正确，请检查括号、引号和逗号'] } }
  }

  const errors: string[] = []
  const accounts: LoginAccount[] = []
  raw.split(/\r?\n/).forEach((line, index) => {
    const text = line.trim()
    if (!text) return
    const account = parseLine(text)
    if (!account.email) {
      errors.push(`第 ${index + 1} 行：没识别出邮箱`)
      return
    }
    const credentialError = accountCredentialError(account)
    if (credentialError) {
      errors.push(`第 ${index + 1} 行 ${account.email}：${credentialError}`)
      return
    }
    accounts.push(account)
  })
  return { accounts, errors }
}

const parsedInput = computed(() => parseInput(input.value))
const parsed = computed<ParsedInput>(() => ({
  errors: parsedInput.value.errors,
  accounts: parsedInput.value.accounts.map((account, index) => ({
    ...account,
    proxy: accountProxyOverrides.value[accountKey(index, account)] ?? account.proxy,
  })),
}))
function resultImportKey(item: LoginResult) {
  return item.ok && item.access_token ? item.access_token : `batch-login-failed:${item.email.trim().toLowerCase()}`
}
const pendingImports = computed(() => results.value.filter(item => !item.imported
  && (item.ok ? Boolean(item.access_token) : Boolean(item.email.trim()))))
const hasUnsavedProxyChanges = computed(() => parsed.value.accounts.some((account, index) => accountProxyChanged(index, account)))
const hasAccountProxyInput = computed(() => parsed.value.accounts.some((account, index) => (
  Boolean(account.proxy.trim() || accountProxyDraft(index, account).trim())
)))

function accountKey(index: number, account: LoginAccount) {
  return `${index}:${account.email}`
}
function accountProxyDraft(index: number, account: LoginAccount) {
  const key = accountKey(index, account)
  return accountProxyDrafts.value[key] ?? account.proxy
}
function accountProxyChanged(index: number, account: LoginAccount) {
  return accountProxyDraft(index, account).trim() !== account.proxy.trim()
}
function updateAccountProxy(index: number, account: LoginAccount, event: Event) {
  const key = accountKey(index, account)
  accountProxyDrafts.value[key] = (event.target as HTMLInputElement).value
  delete accountProxyErrors.value[key]
}
function saveAccountProxy(index: number, account: LoginAccount) {
  const key = accountKey(index, account)
  const value = accountProxyDraft(index, account).trim()
  if (value && !isProxyUrl(value)) {
    accountProxyErrors.value[key] = '请输入完整的 SOCKS5 链接，例如 socks5://user:pass@host:port'
    return
  }
  accountProxyOverrides.value[key] = value
  accountProxyDrafts.value[key] = value
  delete accountProxyErrors.value[key]
  toast.success(value ? '单独代理已保存，将用于本次登录' : '已恢复跟随统一代理')
}
function setAllAccountProxies(value: string) {
  parsed.value.accounts.forEach((account, index) => {
    const key = accountKey(index, account)
    accountProxyOverrides.value[key] = value
    accountProxyDrafts.value[key] = value
    delete accountProxyErrors.value[key]
  })
}
function clearAccountProxies() {
  setAllAccountProxies('')
  toast.success('已清空全部自定义代理，所有账号跟随统一代理')
}
function applyUnifiedProxyToAll() {
  const value = proxy.value.trim()
  if (!value) {
    toast.warning('请先填写统一代理，再应用到全部账号')
    return
  }
  if (!isProxyUrl(value)) {
    toast.error('统一代理格式不正确，请输入完整的 SOCKS5 或 HTTP 代理链接')
    return
  }
  setAllAccountProxies(value)
  toast.success(`已为 ${parsed.value.accounts.length} 个账号应用统一代理`)
}

function continueInput() {
  if (loginBusy.value || importBusy.value) return
  const currentProxy = proxy.value
  const currentConcurrency = concurrency.value
  loginTask.reset()
  proxy.value = currentProxy
  concurrency.value = currentConcurrency
  autoImportState.value = 'idle'
  autoImportSummary.value = ''
  void nextTick(() => batchInput.value?.focus())
}

async function startLogin() {
  if (parsed.value.errors.length) {
    toast.error(parsed.value.errors.join('；'), '账号格式有误')
    return
  }
  if (hasUnsavedProxyChanges.value) {
    toast.warning('请先保存每一行的代理修改，再开始登录')
    return
  }
  if (!parsed.value.accounts.length) {
    toast.warning('请先粘贴至少一个账号')
    return
  }
  if (parsed.value.accounts.length > 500) {
    toast.error('单次最多登录 500 个账号')
    return
  }

  const cleanProxy = proxy.value.trim()
  try {
    // Only remember a plain endpoint. Never save proxy credentials or a stripped substitute.
    if (canRememberProxy(cleanProxy)) window.localStorage.setItem(proxyStorageKey, cleanProxy)
    else window.localStorage.removeItem(proxyStorageKey)
    autoImportState.value = 'idle'
    autoImportSummary.value = ''
    await loginTask.start({
      source_text: input.value,
      accounts: parsed.value.accounts,
      proxy: cleanProxy,
      concurrency: Math.min(30, Math.max(1, Number(concurrency.value) || 5)),
    })
  }
  catch (error) {
    toast.error(hideLinks(errorMessage(error, '登录请求失败')), '协议登录失败', 6000)
  }
}

watch(() => [task.value?.id, task.value?.status] as const, ([id, status], previous) => {
  if (id !== previous?.[0]) {
    autoImportState.value = 'idle'
    autoImportSummary.value = ''
  }
  if (id && status === 'completed' && !autoImportTasks.has(id)) {
    autoImportTasks.add(id)
    void importAccounts(pendingImports.value)
  }
}, { immediate: true, flush: 'post' })

function retryAutoImport() {
  if (task.value && !importBusy.value) void importAccounts(pendingImports.value)
}

async function importAccounts(items: LoginResult[]) {
  const validItems = items.filter(item => !item.imported
    && (item.ok ? Boolean(item.access_token) : Boolean(item.email.trim())))
  if (!validItems.length) {
    autoImportState.value = 'done'
    autoImportSummary.value = '本批账号均已导入，可在账号管理中查看。'
    return
  }
  importBusy.value = true
  autoImportState.value = 'running'
  autoImportSummary.value = `正在提交 ${validItems.length} 个账号，请稍候。`
  try {
    const response = await accountsApi.importAccounts(validItems.map(item => {
      const failed = !item.ok
      return {
        email: item.email,
        access_token: resultImportKey(item),
        account_id: item.account_id,
        proxy: item.proxy || '',
        login_ip: item.login_ip || '',
        login_socks5: item.login_socks5 || '',
        login_ip_source: item.login_ip_source || '',
        login_network_at: item.login_network_at || '',
        platform_access_token: item.platform_access_token || '',
        platform_refresh_token: item.platform_refresh_token || '',
        platform_id_token: item.platform_id_token || '',
        platform_error: item.platform_error || '',
        session_token: item.session_token || '',
        cookie_header: item.cookie_header || '',
        type: failed ? 'free' : item.plan || 'free',
        source_type: failed ? 'batch-login-failed' : 'batch-login',
        status: failed ? '异常' : '正常',
        login_failed: failed,
        last_refresh_error: failed ? hideLinks(item.error || '登录失败') : '',
      }
    }), 'batch-login', { duplicateMode: duplicateMode.value })
    const imported = new Set(validItems.map(resultImportKey))
    results.value.forEach(item => { if (imported.has(resultImportKey(item))) item.imported = true })
    emit('imported')
    const summary = `新增 ${response.added}，跳过 ${response.skipped}，刷新 ${response.refreshed}`
    autoImportState.value = 'done'
    autoImportSummary.value = response.errors.length
      ? `${summary}；${hideLinks(response.errors.join('；'))}`
      : `${summary}，可在账号管理中查看。`
    if (response.errors.length) toast.warning(autoImportSummary.value, '账号已提交，部分检查未通过', 6000)
    else toast.success(summary, '已自动导入账号管理')
  }
  catch (error) {
    autoImportState.value = 'error'
    autoImportSummary.value = hideLinks(errorMessage(error, '导入账号管理失败，请重试'))
    toast.error(autoImportSummary.value, '导入失败', 6000)
  }
  finally { importBusy.value = false }
}
</script>

<style scoped>
.batch-login { --accent: #128b75; color: hsl(var(--foreground)); }
.creating-status { display: flex; align-items: center; justify-content: center; gap: 10px; min-height: 180px; color: hsl(var(--muted-foreground)); font-size: 14px; }
.spinner { display: inline-block; width: 16px; height: 16px; border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.login-workspace { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 14px; }
.workspace-section { min-width: 0; }
.account-section, .settings-section, .proxy-section, .submit-section { grid-column: 1 / -1; }
.account-section, .settings-section { padding: 18px; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 13px; }
.section-heading > div { display: flex; align-items: center; gap: 9px; }
.section-heading h2 { margin: 0; font-size: 14px; font-weight: 650; }
.section-heading > span { color: hsl(var(--muted-foreground)); font-size: 12px; }
.batch-textarea, .batch-input { width: 100%; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--background)); color: hsl(var(--foreground)); font-size: 13px; outline: none; transition: border-color 150ms ease-out, box-shadow 150ms ease-out; }
.batch-textarea { display: block; min-height: 150px; resize: vertical; padding: 12px 14px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; line-height: 1.75; }
.batch-input { display: block; min-height: 40px; padding: 8px 11px; }
.batch-textarea:focus-visible, .batch-input:focus-visible { border-color: var(--accent); box-shadow: 0 0 0 3px rgb(18 139 117 / .12); }
.batch-textarea:disabled, .batch-input:disabled { cursor: not-allowed; opacity: .65; }
.format-help { margin-top: 10px; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.7; }
.format-help summary { width: fit-content; cursor: pointer; color: hsl(var(--foreground)); }
.format-help p { margin: 5px 0 0; }
.input-errors { margin-top: 10px; color: hsl(var(--destructive)); font-size: 12px; overflow-wrap: anywhere; }
.settings-grid { display: grid; grid-template-columns: minmax(0, 1fr) 100px 110px; gap: 12px; }
.field-label { display: flex; align-items: center; gap: 6px; min-height: 20px; margin-bottom: 7px; font-size: 12px; font-weight: 600; }
.field-label small { color: hsl(var(--muted-foreground)); font-size: 11px; font-weight: 400; }
.private-field-wrap { position: relative; display: block; min-width: 0; }
.private-field:not(:focus):not(:placeholder-shown) { color: transparent; -webkit-text-fill-color: transparent; }
.private-preview { position: absolute; inset-inline: 12px; top: 50%; overflow: hidden; transform: translateY(-50%); pointer-events: none; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; }
.private-field:focus + .private-preview { display: none; }
.concurrency-help { position: relative; }
.concurrency-help summary { display: grid; width: 18px; height: 18px; cursor: pointer; list-style: none; place-items: center; border: 1px solid hsl(var(--border)); border-radius: 50%; color: hsl(var(--muted-foreground)); font-size: 11px; }
.concurrency-help summary::-webkit-details-marker { display: none; }
.concurrency-help p { position: absolute; z-index: 20; top: 24px; right: 0; width: 250px; padding: 10px 12px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--card)); box-shadow: 0 12px 30px -18px rgb(16 24 40 / .45); color: hsl(var(--foreground)); font-size: 12px; font-weight: 400; line-height: 1.6; }
.proxy-section { overflow: visible; border: 1px solid hsl(var(--border)); border-radius: 12px; background: hsl(var(--card)); }
.proxy-section > summary { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 13px 16px; cursor: pointer; list-style: none; }
.proxy-section > summary::-webkit-details-marker { display: none; }
.proxy-section > summary > span:first-child { display: flex; align-items: baseline; gap: 9px; }
.proxy-section > summary b { font-size: 13px; }
.proxy-section > summary small, .account-count { color: hsl(var(--muted-foreground)); font-size: 11px; }
.proxy-toolbar { display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 14px; border-top: 1px solid hsl(var(--border)); background: hsl(var(--muted) / .2); }
.account-proxy-list { max-height: 330px; overflow-y: auto; border-top: 1px solid hsl(var(--border)); }
.account-proxy-list > li { display: grid; grid-template-columns: minmax(0, .85fr) minmax(280px, 1.15fr); align-items: center; gap: 16px; padding: 12px 14px; border-bottom: 1px solid hsl(var(--border)); }
.account-proxy-list > li:last-child { border-bottom: 0; }
.account-identity { display: flex; align-items: center; gap: 10px; min-width: 0; }
.account-index { display: grid; flex: none; width: 28px; height: 28px; place-items: center; border-radius: 7px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-family: ui-monospace, monospace; font-size: 10px; }
.account-identity > div { min-width: 0; }
.account-identity p { overflow: hidden; margin: 0; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; font-weight: 550; }
.account-identity small { display: block; overflow: hidden; margin-top: 3px; color: hsl(var(--muted-foreground)); text-overflow: ellipsis; white-space: nowrap; font-size: 10px; }
.account-proxy-editor > div { display: flex; align-items: center; gap: 7px; }
.account-proxy-editor .batch-input { min-width: 0; font-size: 11px; }
.account-proxy-editor button { flex: none; min-height: 40px; }
.account-proxy-editor > p { margin: 5px 0 0; color: hsl(var(--destructive)); font-size: 11px; }
.submit-section { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 18px; border: 1px solid rgb(18 139 117 / .2); border-radius: 12px; background: rgb(18 139 117 / .055); }
.submit-section strong { font-size: 13px; }
.submit-section p { margin: 4px 0 0; color: hsl(var(--muted-foreground)); font-size: 11px; }
.submit-section button { flex: none; min-width: 120px; }

/* C：去掉卡片边界，将进阶代理默认收起。 */
.batch-login--c .login-workspace { max-width: 760px; margin-inline: auto; gap: 4px; }
.batch-login--c .account-section, .batch-login--c .settings-section { padding: 18px 4px; border: 0; border-bottom: 1px solid hsl(var(--border)); border-radius: 0; background: transparent; box-shadow: none; }
.batch-login--c .section-heading { margin-bottom: 10px; }
.batch-login--c .account-section .batch-textarea { min-height: 190px; border-color: hsl(var(--border)); }
.batch-login--c .settings-grid { grid-template-columns: minmax(0, 1fr) 90px 100px; }
.batch-login--c .proxy-section { margin-top: 10px; border-style: dashed; background: transparent; }
.batch-login--c .submit-section { margin-top: 14px; padding-inline: 4px; border: 0; background: transparent; }

.task-view { overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 14px; background: hsl(var(--card)); }
.task-view__heading { display: flex; align-items: center; justify-content: space-between; gap: 20px; padding: 24px; background: linear-gradient(120deg, rgb(18 139 117 / .09), transparent 70%); }
.task-state { display: inline-flex; margin-bottom: 9px; padding: 3px 8px; border-radius: 999px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-size: 11px; }
.task-state[data-running="true"] { background: rgb(18 139 117 / .12); color: var(--accent); }
.task-view__heading h2 { margin: 0; font-size: 19px; font-weight: 650; }
.task-view__heading p { margin: 6px 0 0; color: hsl(var(--muted-foreground)); font-size: 12px; }
.task-view__heading > strong { color: var(--accent); font-size: 40px; font-weight: 650; letter-spacing: -.04em; }
.task-view__heading > strong small { margin-left: 2px; font-size: 16px; }
.task-progress { padding: 20px 24px; }
.task-progress__labels { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 9px; font-size: 12px; }
.task-progress__labels span:last-child { color: hsl(var(--muted-foreground)); }
.task-progress__track { overflow: hidden; height: 8px; border-radius: 999px; background: hsl(var(--muted)); }
.task-progress__track span { display: block; height: 100%; border-radius: inherit; background: var(--accent); transition: width .3s ease; }
.task-progress > p { margin: 10px 0 0; color: hsl(var(--muted-foreground)); font-size: 11px; }
.import-state { display: flex; align-items: center; gap: 12px; margin: 0 24px 22px; padding: 13px 14px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / .25); }
.import-state__icon { display: grid; flex: none; width: 30px; height: 30px; place-items: center; border-radius: 50%; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-weight: 700; }
.import-state > div { min-width: 0; flex: 1; }
.import-state strong { font-size: 12px; }
.import-state p { margin: 3px 0 0; color: hsl(var(--muted-foreground)); font-size: 11px; overflow-wrap: anywhere; }
.import-state[data-state="done"] { border-color: rgb(18 139 117 / .22); background: rgb(18 139 117 / .055); }
.import-state[data-state="done"] .import-state__icon { background: var(--accent); color: white; }
.import-state[data-state="error"] { border-color: hsl(var(--destructive) / .25); }
.import-state[data-state="error"] .import-state__icon { background: hsl(var(--destructive)); color: white; }
.sync-error { margin: -8px 24px 20px; color: #b97a2b; font-size: 12px; }
.task-actions { display: flex; justify-content: flex-end; margin: -8px 24px 22px; }
.batch-login--c .task-actions { margin-inline: 0; }
.batch-login--c .task-view { max-width: 680px; margin: 40px auto 0; border: 0; background: transparent; }
.batch-login--c .task-view__heading { padding-inline: 0; background: transparent; }
.batch-login--c .task-progress { padding-inline: 0; }
.batch-login--c .import-state { margin-inline: 0; }
.batch-login--c .task-view__heading > strong { font-size: 48px; }

@media (max-width: 800px) {
  .account-proxy-list > li { grid-template-columns: 1fr; gap: 10px; }
}
@media (max-width: 560px) {
  .settings-grid, .batch-login--c .settings-grid { grid-template-columns: 1fr 1fr; }
  .proxy-setting { grid-column: 1 / -1; }
  .field-label small { flex-basis: 100%; }
  .account-section, .settings-section { padding: 14px; }
  .submit-section { align-items: stretch; flex-direction: column; }
  .submit-section button { width: 100%; }
  .task-view__heading { padding: 18px; }
  .task-view__heading h2 { font-size: 16px; }
  .task-view__heading > strong { font-size: 32px; }
  .task-progress { padding: 18px; }
  .import-state { margin: 0 18px 18px; }
}
@media (prefers-reduced-motion: reduce) {
  .spinner { animation: none; }
  .task-progress__track span { transition: none; }
}
</style>
