<template>
  <div class="space-y-4">
    <p v-if="loginBusy && !task" class="text-sm text-muted-foreground" role="status">正在创建后台任务…</p>
    <LoginProgress detail @view="resultFilter = $event" />
    <div v-if="task" class="flex flex-wrap items-center justify-between gap-3">
      <Button variant="outline" size="sm" @click="emit('close')">{{ loginBusy ? '在后台运行' : '返回账号管理' }}</Button>
      <Button v-if="!loginBusy" variant="outline" size="sm" :disabled="importBusy" @click="showInput = !showInput">{{ showInput ? '收起输入' : '填写新账号' }}</Button>
    </div>
    <PagePanel v-if="(!task || showInput) && !loginBusy" class="space-y-4">
      <div class="space-y-2">
        <div class="flex items-center justify-between gap-2">
          <label for="batch-login-input" class="text-sm font-medium">账号信息</label>
          <span class="text-xs text-muted-foreground">每行一个，最多 30 个</span>
        </div>
        <textarea
          id="batch-login-input"
          v-model="input"
          spellcheck="false"
          autocomplete="off"
          autocapitalize="off"
          class="batch-textarea"
          :disabled="loginBusy"
          placeholder="user@example.com----密码"
        />
        <details class="text-xs leading-5 text-muted-foreground">
          <summary class="w-fit cursor-pointer">支持的格式</summary>
          <p class="mt-1">支持密码、TOTP、收码 API、Hotmail 自动收码和代理。字段可用 ----、竖线、Tab、冒号或逗号分隔，也可以粘贴 JSON 数组。</p>
          <p>Hotmail：邮箱----密码----client_id----refresh_token（密码可留空，收码凭据必须完整）</p>
        </details>
      </div>

      <div class="grid gap-3 sm:grid-cols-[minmax(0,1fr)_6rem]">
        <label class="min-w-0 space-y-1.5 text-sm">
          <span class="font-medium">统一代理</span>
          <span class="ml-2 text-xs text-muted-foreground">可选 · 单个账号的设置优先</span>
          <span class="relative block">
            <input
              v-model="proxy"
              type="text"
              class="batch-input private-field font-mono"
              :placeholder="SOCKS5_PLACEHOLDER"
              autocomplete="off"
              autocapitalize="off"
              spellcheck="false"
              :disabled="loginBusy"
            >
            <span v-if="proxy" aria-hidden="true" class="private-preview truncate font-mono">
              {{ proxyDisplayUrl(proxy) }}
            </span>
          </span>
        </label>
        <div class="space-y-1.5 text-sm font-medium">
          <div class="flex items-center gap-1.5">
            <label for="batch-login-concurrency">并发数</label>
            <details class="concurrency-help">
              <summary aria-label="查看并发数说明" title="并发数说明">?</summary>
              <p>表示同时登录的账号数量。比如 30 个账号、并发 5，会分 6 批处理；数值越大通常越快，但更占网络资源，也更容易触发上游限制。不确定时保持默认 5。</p>
            </details>
          </div>
          <input
            id="batch-login-concurrency"
            v-model.number="concurrency"
            type="number"
            min="1"
            max="30"
            class="batch-input"
            :disabled="loginBusy"
          >
        </div>
      </div>

      <ul v-if="parsed.errors.length" class="space-y-1 break-words text-sm text-destructive" role="alert">
        <li v-for="message in parsed.errors" :key="message">{{ message }}</li>
      </ul>
      <details v-if="parsed.accounts.length" class="rounded-lg border border-border text-sm" open>
        <summary class="cursor-pointer bg-muted/30 px-3 py-2 font-medium">
          已识别 {{ parsed.accounts.length }} 个账号
        </summary>
        <div class="flex flex-wrap items-center gap-2 border-t border-border px-3 py-2">
          <Button
            size="xs"
            variant="outline"
            :disabled="loginBusy || !hasAccountProxyInput"
            @click="clearAccountProxies"
          >
            清空自定义代理
          </Button>
          <Button
            size="xs"
            variant="outline"
            title="把当前统一代理复制到每个账号，并保存用于本次登录"
            :disabled="loginBusy"
            @click="applyUnifiedProxyToAll"
          >
            统一代理应用到全部
          </Button>
          <span class="text-xs text-muted-foreground">批量设置会直接保存，无需再逐行确认。</span>
        </div>
        <ul class="max-h-60 divide-y divide-border overflow-y-auto border-t border-border">
          <li v-for="(account, index) in parsed.accounts" :key="accountKey(index, account)"
            class="grid items-center gap-2 px-3 py-3 lg:grid-cols-[minmax(0,0.85fr)_minmax(16rem,1.15fr)] lg:gap-4">
            <div class="min-w-0">
              <p class="break-all">{{ account.email }}</p>
              <p class="text-xs text-muted-foreground">{{ verificationSummary(account) }}</p>
            </div>
            <div class="min-w-0 space-y-1">
              <div class="flex items-end gap-2">
                <label class="min-w-0 flex-1 space-y-1">
                  <span class="text-xs font-medium text-muted-foreground">单独代理（可选）</span>
                  <input
                    :value="accountProxyDraft(index, account)"
                    type="text"
                    class="batch-input font-mono text-xs"
                    :placeholder="proxy.trim() ? '留空使用统一代理' : SOCKS5_PLACEHOLDER"
                    :aria-label="`第 ${index + 1} 个账号的单独代理`"
                    autocomplete="off"
                    autocapitalize="off"
                    spellcheck="false"
                    :disabled="loginBusy"
                    @input="updateAccountProxy(index, account, $event)"
                  >
                </label>
                <Button
                  size="xs"
                  variant="outline"
                  class="h-10 shrink-0"
                  :disabled="loginBusy || !accountProxyChanged(index, account)"
                  @click="saveAccountProxy(index, account)"
                >
                  保存修改
                </Button>
              </div>
              <p v-if="accountProxyErrors[accountKey(index, account)]" class="text-xs text-destructive" role="alert">
                {{ accountProxyErrors[accountKey(index, account)] }}
              </p>
            </div>
          </li>
        </ul>
      </details>

      <div class="flex flex-wrap items-center gap-3">
        <Button :disabled="loginBusy || importBusy || !parsed.accounts.length || !!parsed.errors.length" @click="startLogin">
          {{ loginBusy ? '正在登录…' : '开始登录' }}
        </Button>
        <span v-if="loginBusy" class="text-sm text-muted-foreground" role="status">
          正在处理 {{ parsed.accounts.length }} 个账号，请勿关闭页面。
        </span>
      </div>
    </PagePanel>

    <p v-if="task" class="text-xs text-muted-foreground">关闭抽屉或刷新页面后可继续查看。结果保留 1 小时，服务重启会结束尚未完成的任务。</p>
    <PagePanel v-if="task" class="space-y-5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-base font-medium text-foreground">{{ loginBusy ? '实时进度' : '登录结果' }}</h2>
          <p class="mt-1 text-sm text-muted-foreground">成功 {{ task.success }} 个，失败 {{ task.failed }} 个，处理中 {{ task.running }} 个，待处理 {{ task.pending }} 个</p>
        </div>
        <div class="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" @click="emit('close')">返回账号管理</Button>
          <Button size="sm" :disabled="importBusy || !pendingImports.length" @click="importAccounts(pendingImports)">
            {{ importBusy ? '正在入池…' : `导入成功账号（${pendingImports.length}）` }}
          </Button>
        </div>
      </div>

      <div class="flex flex-wrap gap-2" role="group" aria-label="筛选登录结果">
        <button v-for="filter in [['all', '全部'], ['success', '成功'], ['failed', '失败'], ['pending', '处理中 / 待处理']]"
          :key="filter[0]" class="rounded-md border border-border px-3 py-1.5 text-sm"
          :class="resultFilter === filter[0] ? 'bg-muted font-medium' : 'text-muted-foreground'"
          :aria-pressed="resultFilter === filter[0]" @click="resultFilter = filter[0]">{{ filter[1] }}</button>
      </div>
      <p v-if="!shownResults.length && !pendingItems.length" class="text-sm text-muted-foreground">暂无符合条件的账号</p>
      <ul class="divide-y divide-border border-t border-border text-sm">
        <li v-for="item in pendingItems" :key="'pending-' + item.index" class="flex items-center justify-between gap-3 py-3">
          <span class="break-all">{{ item.email }}</span>
          <span class="shrink-0 text-muted-foreground">{{ item.state === 'running' ? '正在登录…' : '待处理' }}</span>
        </li>
        <li v-for="(item, index) in shownResults" :key="index"
          class="grid items-center gap-3 py-3 last:pb-0 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_7rem]">
          <div class="min-w-0 space-y-1">
            <p class="break-all font-medium">{{ item.email }}</p>
            <div class="flex flex-wrap items-baseline gap-2 text-xs text-muted-foreground">
              <span class="inline-flex items-center rounded-full px-2 py-0.5 font-medium ring-1 ring-inset"
                :class="resultStatus(item).className">
                {{ resultStatus(item).label }}
              </span>
              <span v-if="item.ok && item.plan">{{ item.plan }}</span>
              <span>{{ formatDuration(item.duration_ms) }}</span>
            </div>
            <p v-if="needsTOTP(item)" class="break-words text-xs text-amber-600 dark:text-amber-400">
              该账号已开启双重验证，请提供 TOTP 密钥后重新登录。
            </p>
            <p v-else-if="!item.ok" class="break-words text-xs text-destructive">{{ hideLinks(item.error || '未知错误') }}</p>
            <p v-else-if="item.platform_access_token" class="text-xs text-muted-foreground">Platform 已授权</p>
            <p v-else class="break-words text-xs text-amber-600">
              Platform 未授权，暂时无法提取 API Key{{ item.platform_error ? ' · ' + hideLinks(item.platform_error) : '' }}
            </p>
          </div>
          <div class="min-w-0 space-y-1 text-xs text-muted-foreground">
            <p>出口 IP <span class="break-all font-mono text-foreground">{{ (item.ok && item.login_ip) || '未记录' }}</span></p>
            <p v-if="item.ok && item.login_socks5" class="break-all">SOCKS5 <span class="font-mono">{{ item.login_socks5 }}</span></p>
          </div>
          <div v-if="item.ok && item.access_token" class="md:text-right">
            <Button
              size="sm"
              variant="outline"
              :disabled="importBusy || item.imported"
              @click="importAccounts([item])"
            >
              {{ item.imported ? '已入池' : '导入账号池' }}
            </Button>
          </div>
        </li>
      </ul>
      <p v-if="results.some(item => item.ok && item.login_ip)" class="text-xs text-muted-foreground">
        出口 IP 来自登录时的独立查询，轮换代理的地址可能变化。
      </p>
    </PagePanel>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button } from 'nanocat-ui'
import PagePanel from '@/components/ai/PagePanel.vue'
import { storeToRefs } from 'pinia'
import { useBatchLoginStore, type LoginResult } from '@/stores/batchLogin'
import LoginProgress from './accounts/LoginProgress.vue'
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

const emit = defineEmits<{
  close: []
  imported: []
}>()

const toast = useToast()
const input = ref('')
const proxyStorageKey = 'batch-login.proxy'
const proxy = ref(window.localStorage.getItem(proxyStorageKey) || '')
const accountProxyOverrides = ref<Record<string, string>>({})
const accountProxyDrafts = ref<Record<string, string>>({})
const accountProxyErrors = ref<Record<string, string>>({})
const concurrency = ref(5)
const loginTask = useBatchLoginStore()
const { task, busy: loginBusy, importBusy, results } = storeToRefs(loginTask)
const props = defineProps<{ filter?: string }>()
const resultFilter = ref(props.filter || 'all')
const showInput = ref(false)
watch(() => props.filter, value => { resultFilter.value = value || 'all' })
const shownResults = computed(() => results.value.filter(item => resultFilter.value === 'all'
  || (resultFilter.value === 'success' && item.ok) || (resultFilter.value === 'failed' && !item.ok)))
const pendingItems = computed(() => ['all', 'pending'].includes(resultFilter.value)
  ? task.value?.items.filter(item => item.state === 'pending' || item.state === 'running') || [] : [])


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
        isProxy = Boolean(parsed.port)
          && !parsed.search
          && !parsed.hash
          && (!parsed.pathname || parsed.pathname === '/')
      }
      catch {
        isProxy = false
      }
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
  if (!account.totp_secret && /^[A-Za-z2-7]{16,}={0,8}$/.test(value) && !value.includes('@')) {
    account.totp_secret = value.toUpperCase()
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
    catch {
      return { accounts: [], errors: ['JSON 格式不正确，请检查括号、引号和逗号'] }
    }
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
const pendingImports = computed(() => results.value.filter(item => item.ok && item.access_token && !item.imported))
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

function needsTOTP(item: LoginResult) {
  const message = item.error || ''
  return !item.ok && (message.includes('账号需要身份验证器验证码') || message.includes('未提供 TOTP 密钥'))
}

function resultStatus(item: LoginResult) {
  if (item.ok) {
    return { label: '登录成功', className: 'bg-emerald-500/10 text-emerald-700 ring-emerald-600/20 dark:text-emerald-400' }
  }
  const message = item.error || ''
  if (needsTOTP(item)) {
    return { label: '已开启双重验证', className: 'bg-amber-500/10 text-amber-700 ring-amber-600/20 dark:text-amber-400' }
  }
  if (message.includes('账号不存在') || message.includes('已被删除') || message.includes('已停用')) {
    return { label: '账号已停用', className: 'bg-slate-500/10 text-slate-700 ring-slate-600/20 dark:text-slate-300' }
  }
  if (message.includes('change your password') || message.includes('修改密码')) {
    return { label: '需要修改密码', className: 'bg-orange-500/10 text-orange-700 ring-orange-600/20 dark:text-orange-400' }
  }
  if (message.includes('Hotmail 邮箱鉴权失败')) {
    return { label: '邮箱授权失效', className: 'bg-violet-500/10 text-violet-700 ring-violet-600/20 dark:text-violet-400' }
  }
  if (message.includes('获取邮箱验证码失败')) {
    return { label: '邮箱收码失败', className: 'bg-purple-500/10 text-purple-700 ring-purple-600/20 dark:text-purple-400' }
  }
  if (message.includes('邮箱或密码错误')) {
    return { label: '账号或密码错误', className: 'bg-red-500/10 text-red-700 ring-red-600/20 dark:text-red-400' }
  }
  if (['打开 chatgpt.com 失败', 'connection refused', 'timeout', 'timed out', '代理连接失败', '网络连接失败']
    .some(text => message.toLowerCase().includes(text.toLowerCase()))) {
    return { label: '网络连接失败', className: 'bg-sky-500/10 text-sky-700 ring-sky-600/20 dark:text-sky-400' }
  }
  return { label: '登录失败', className: 'bg-red-500/10 text-red-700 ring-red-600/20 dark:text-red-400' }
}

function formatDuration(milliseconds: number) {
  const seconds = Math.max(0, Math.round(Number(milliseconds || 0) / 1000))
  return seconds >= 60 ? `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒` : `${seconds} 秒`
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
  if (parsed.value.accounts.length > 30) {
    toast.error('单次最多登录 30 个账号')
    return
  }

  const cleanProxy = proxy.value.trim()
  try {
    // Only remember a plain endpoint. Never save proxy credentials or a stripped substitute.
    if (canRememberProxy(cleanProxy)) {
      window.localStorage.setItem(proxyStorageKey, cleanProxy)
    }
    else {
      window.localStorage.removeItem(proxyStorageKey)
    }
    await loginTask.start({
      accounts: parsed.value.accounts,
      proxy: cleanProxy,
      concurrency: Math.min(30, Math.max(1, Number(concurrency.value) || 5)),
    })
    showInput.value = false
    resultFilter.value = 'all'
  }
  catch (error) {
    toast.error(hideLinks(errorMessage(error, '登录请求失败')), '协议登录失败', 6000)
  }
}

async function importAccounts(items: LoginResult[]) {
  const validItems = items.filter(item => item.ok && item.access_token && !item.imported)
  if (!validItems.length) return
  importBusy.value = true
  try {
    const response = await accountsApi.importAccounts(validItems.map(item => ({
      email: item.email,
      access_token: item.access_token,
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
      type: item.plan || 'free',
      source_type: 'batch-login',
      status: '正常',
    })), 'batch-login')
    const imported = new Set(validItems.map(item => item.access_token))
    results.value.forEach(item => { if (imported.has(item.access_token)) item.imported = true })
    emit('imported')
    const summary = `新增 ${response.added}，跳过 ${response.skipped}，刷新 ${response.refreshed}`
    if (response.errors.length) {
      toast.warning(`${summary}；${hideLinks(response.errors.join('；'))}`, '账号已提交，部分检查未通过', 6000)
    }
    else {
      toast.success(summary, '已导入账号池')
    }
  }
  catch (error) {
    toast.error(hideLinks(errorMessage(error, '导入账号池失败')), '导入失败', 6000)
  }
  finally {
    importBusy.value = false
  }
}
</script>

<style scoped>
.batch-textarea,
.batch-input {
  width: 100%;
  border: 1px solid hsl(var(--border));
  border-radius: 0.5rem;
  background: hsl(var(--background));
  color: hsl(var(--foreground));
  font-size: 0.875rem;
  outline: none;
  transition: border-color 150ms ease-out, box-shadow 150ms ease-out;
}

.batch-textarea {
  display: block;
  min-height: 7rem;
  resize: vertical;
  padding: 0.75rem 1rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  line-height: 1.75;
}

.batch-input {
  display: block;
  min-height: 2.5rem;
  padding: 0.5rem 0.75rem;
}

.batch-textarea:focus-visible,
.batch-input:focus-visible {
  border-color: hsl(var(--ring));
  box-shadow: 0 0 0 2px hsl(var(--ring) / 0.2);
}

.batch-textarea:disabled,
.batch-input:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

.concurrency-help {
  position: relative;
}

.concurrency-help summary {
  display: grid;
  width: 1.25rem;
  height: 1.25rem;
  cursor: pointer;
  list-style: none;
  place-items: center;
  border: 1px solid hsl(var(--border));
  border-radius: 999px;
  color: hsl(var(--muted-foreground));
  font-size: 0.75rem;
  line-height: 1;
  outline: none;
}

.concurrency-help summary::-webkit-details-marker {
  display: none;
}

.concurrency-help summary:hover,
.concurrency-help summary:focus-visible {
  border-color: hsl(var(--ring));
  color: hsl(var(--foreground));
  box-shadow: 0 0 0 2px hsl(var(--ring) / 0.2);
}

.concurrency-help p {
  position: absolute;
  z-index: 20;
  top: 1.625rem;
  right: 0;
  width: 16rem;
  padding: 0.625rem 0.75rem;
  border: 1px solid hsl(var(--border));
  border-radius: 0.5rem;
  background: hsl(var(--card));
  box-shadow: 0 12px 30px -18px rgb(16 24 40 / 0.45);
  color: hsl(var(--foreground));
  font-size: 0.75rem;
  font-weight: 400;
  line-height: 1.6;
}

.private-field:not(:focus):not(:placeholder-shown) {
  color: transparent;
  -webkit-text-fill-color: transparent;
}

.private-preview {
  position: absolute;
  inset-inline: 0.8rem;
  top: 50%;
  transform: translateY(-50%);
  pointer-events: none;
}

.private-field:focus + .private-preview {
  display: none;
}
</style>
