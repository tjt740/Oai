<template>
  <ModalShell open close-on-backdrop max-width="43rem" @close="emit('close')">
    <div ref="panel" tabindex="-1" class="ac-surface ac-detail" @keydown.esc="emit('close')">
      <ModalHeader title="账号详情" compact :show-close="false">
        <template #actions>
          <button type="button" class="ac-icon" aria-label="关闭详情" @click="emit('close')">
            <AccountIcon name="close" :size="18" />
          </button>
        </template>
      </ModalHeader>
      <PageLoadingState v-if="!item && !error" compact title="正在读取资料" />
      <div v-else-if="error" role="alert" class="ac-empty">{{ error }}</div>
      <div v-else-if="item" class="ac-detail-body">
        <div class="ac-identity">
          <AccountAvatar :text="displayName(item)" />
          <div class="min-w-0">
            <strong class="break-all text-base" translate="no">{{ displayName(item) }}</strong>
            <div class="ac-tags mt-1 flex-wrap">
              <span class="ac-plan">{{ item.type }}</span>
              <span class="ac-status" :data-tone="item.status_category"><i class="ac-dot" />{{ item.status_label }}</span>
              <del v-if="item.deleted_at" class="ac-status" data-tone="abnormal">已删除</del>
              <span>{{ groupLabel(item) }}</span>
            </div>
          </div>
        </div>
        <section v-for="section in sections" :key="section.title">
          <h3>{{ section.title }}</h3>
          <dl class="ac-fields">
            <div v-for="[label, value] in section.fields" :key="label">
              <dt>{{ label }}</dt>
              <dd>
                <AccountCopyCell v-if="value" :value="value" :label="label" full @copy="copyField" />
                <span v-else class="text-muted-foreground">未记录</span>
                <IpCountry v-if="label === '登录出口 IP'" :ip="item.login_ip" />
              </dd>
            </div>
          </dl>
        </section>
      </div>
    </div>
  </ModalShell>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { accountDataApi, type ProfileDetail } from '@/api/accountData'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalShell from '@/components/ai/ModalShell.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import { useToast } from '@/composables/useToast'
import AccountAvatar from './AccountAvatar.vue'
import AccountIcon from './AccountIcon.vue'
import AccountCopyCell from './AccountCopyCell.vue'
import IpCountry from './IpCountry.vue'
import { authLabel, displayName, groupLabel, writeClipboard } from './profileView'

const props = defineProps<{ id: string }>()
const emit = defineEmits<{ close: [] }>()
const toast = useToast()
const item = ref<ProfileDetail>()
const error = ref('')
const panel = ref<HTMLElement>()
const controller = new AbortController()
const previous = document.activeElement as HTMLElement | null

onMounted(async () => {
  panel.value?.focus({ preventScroll: true })
  try {
    item.value = await accountDataApi.detail(props.id, controller.signal)
  } catch (err) {
    if (!controller.signal.aborted) error.value = err instanceof Error ? err.message : '读取失败'
  }
})
onBeforeUnmount(() => {
  controller.abort()
  previous?.focus({ preventScroll: true })
})

async function copyField(value: string, label: string) {
  try {
    await writeClipboard(value)
    toast.success(label + '已复制')
  } catch {
    toast.error('复制失败，请检查剪贴板权限')
  }
}

const sections = computed(() => {
  const row = item.value
  if (!row) return []
  return [
    { title: '基本信息', fields: [
      ['邮箱', row.email], ['登录用户名', row.username], ['账号 ID', row.account_id], ['用户 ID', row.user_id],
      ['创建人', row.created_by_admin || '历史数据'], ['账号组', groupLabel(row)],
    ] },
    { title: '认证与网络', fields: [
      ['认证方式', authLabel(row.auth_type)], ['来源', row.source_type], ['client_id', row.client_id],
      ['密码', row.has_password ? '已配置' : '未记录'], ['refresh_token', row.has_refresh_token ? '已配置' : '未记录'],
      ['登录出口 IP', row.login_ip], ['登录 SOCKS5', row.login_socks5],
    ] },
    { title: '时间记录（北京时间）', fields: [
      ['创建时间', row.created_at], ['最后修改', row.updated_at], ['最后使用', row.last_used_at],
      ['最后检测', row.last_remote_checked_at], ['恢复时间', row.restore_at],
      ...(row.deleted_at ? [['删除时间', row.deleted_at]] : []),
    ] },
  ]
})
</script>

<style scoped>
h3 { font-weight: 600; padding: 0 0 9px; margin-bottom: 12px; border-bottom: 1px solid var(--line); }
.ac-tags { overflow-wrap: anywhere; }
.ac-detail-body { overflow-y: auto; max-height: calc(100dvh - 100px); }
@container (max-width: 400px) {
  .ac-fields { grid-template-columns: minmax(0, 1fr); }
}
</style>
