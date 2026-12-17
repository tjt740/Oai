<template>
  <section class="ac-surface" aria-label="账号资料">
    <form class="profile-filters" @submit.prevent="apply">
      <div class="profile-search">
        <label for="profile-search">账号搜索 <span>粘贴多个邮箱可直接查找</span></label>
        <div class="ac-search">
          <AccountIcon name="search" :size="18" />
          <textarea id="profile-search" :value="draft.search" aria-label="账号搜索" spellcheck="false" autocapitalize="none"
            placeholder="搜索邮箱、用户名或 ID" :rows="Math.min(4, draft.search.split('\n').length)"
            @input="onSearch" @keydown.enter="onEnter" @keydown.esc="draft.search = ''" />
          <button v-if="draft.search" class="ac-icon" type="button" aria-label="清空搜索" @click="draft.search = ''">
            <AccountIcon name="close" />
          </button>
        </div>
      </div>

      <div>
        <span>创建人</span>
        <GroupedSelectMenu :model-value="draft.owner === null ? '' : ':' + draft.owner" block searchable aria-label="创建人"
          :options="ownerOptions" @update:model-value="draft.owner = $event ? String($event).slice(1) : null" />
      </div>
      <div>
        <span>账号组</span>
        <GroupedSelectMenu :model-value="draft.group_id === null ? '' : ':' + draft.group_id" block searchable aria-label="账号组"
          :options="groupOptions" @update:model-value="draft.group_id = $event ? String($event).slice(1) : null" />
      </div>
      <div class="profile-dates" role="group" aria-label="创建时间">
        <span>创建时间 <span>北京时间</span></span>
        <div>
          <input v-model="draft.start_date" type="date" aria-label="开始日期" class="ui-input-sm" />
          至
          <input v-model="draft.end_date" type="date" aria-label="结束日期" class="ui-input-sm" />
        </div>
      </div>
      <div>
        <span>认证方式</span>
        <GroupedSelectMenu v-model="draft.auth_type" :options="authOptions" block aria-label="认证方式" />
      </div>
      <div>
        <span>账号状态</span>
        <GroupedSelectMenu :model-value="effectiveStatus" :options="[...statusOptions]" block aria-label="账号状态"
          @update:model-value="setStatus" />
      </div>
      <div class="profile-actions">
        <button type="submit" class="profile-button ac-primary"><AccountIcon name="search" :size="15" />筛选</button>
        <button type="button" class="profile-button" @click="reset">重置</button>
        <button type="button" class="profile-button" aria-label="刷新列表" title="刷新列表" :disabled="loading" @click="load()">
          <AccountIcon name="refresh" :class="{ 'animate-spin': loading }" />
        </button>
      </div>
    </form>

    <div v-if="batch" class="profile-batch" role="status">
      <strong>已匹配邮箱 {{ batch.matched }} / {{ batch.total }}</strong>
      <details v-if="batch.unmatched.length">
        <summary>当前筛选下未匹配 {{ batch.unmatched.length }}</summary>
        <pre translate="no">{{ batch.unmatched.join('\n') }}</pre>
      </details>
    </div>

    <div class="profile-tools">
      <div>
        <label class="inline-flex items-center gap-2">
          <input class="ac-check" type="checkbox" :checked="allChecked" :indeterminate="selectedHere > 0 && !allChecked"
            :disabled="!rows.length" @change="togglePage(($event.target as HTMLInputElement).checked)" />
          全选本页
        </label>
        <span class="profile-count">筛选结果 <b>{{ loading ? '…' : total }}</b> · 已选 <b>{{ selected.size }}</b></span>
        <button class="profile-button ac-primary" :disabled="!selected.size || loading || copying" @click="copy([...selected])">
          <AccountIcon name="copy" :size="15" />{{ copying ? '复制中…' : '复制所选' }}
        </button>
        <button class="ac-clear" :disabled="!selected.size" @click="selected.clear()">清空选择</button>
      </div>
      <div>
        <span>复制格式</span>
        <GroupedSelectMenu v-model="format" :disabled="copying" aria-label="复制格式" :options="copyOptions" />
        <label class="inline-flex items-center gap-1.5">
          <input v-model="showLine" type="checkbox" class="ac-check" />显示预览
        </label>
      </div>
    </div>
    <div class="profile-hint">
      <span>跨页保留勾选，重新筛选后清空。</span>
      <code translate="no">{{ formatHint }}</code>
    </div>

    <div v-if="error" class="ac-empty" role="alert">
      <strong>资料加载失败</strong>{{ error }}
      <button class="ac-clear" @click="load()">重试</button>
    </div>
    <PageLoadingState v-else-if="loading" title="正在加载账号资料" />
    <div v-else-if="!rows.length" class="ac-empty">
      <AccountIcon name="search" :size="26" />
      <strong>没有符合条件的账号</strong>
      <button class="ac-clear" @click="reset">重置筛选</button>
    </div>
    <ProfileList v-else v-slot="{ row }" :rows="rows">
      <article class="profile-row" :class="{ 'is-selected': selected.has(row.id) }"
        :data-account-id="row.id">
        <input type="checkbox" class="ac-check" :checked="selected.has(row.id)" :aria-label="'选择 ' + displayName(row)"
          @change="toggle(row.id, ($event.target as HTMLInputElement).checked)" />
        <AccountAvatar :text="displayName(row)" />
        <div class="profile-main">
          <div class="profile-heading">
            <button class="profile-email" translate="no" :title="displayName(row)" @click="detailId = row.id">{{ displayName(row) }}</button>
            <div class="ac-tags">
              <span class="ac-plan" :data-plan="row.type.toLowerCase()">{{ row.type }}</span>
              <span>{{ authLabel(row.auth_type) }}</span>
              <span class="ac-status" :data-tone="row.status_category"><i class="ac-dot" />{{ row.status_label }}</span>
              <del v-if="row.deleted_at" class="ac-status" data-tone="abnormal" :title="'删除于 ' + row.deleted_at">已删除</del>
            </div>
          </div>
          <div class="profile-meta">
            <span><AccountIcon name="folder" :size="14" />{{ groupLabel(row) }}</span>
            <span>创建人 {{ row.created_by_admin || '历史数据' }}</span>
            <span>创建于 {{ row.created_at || '未记录' }}</span>
          </div>
        </div>
        <div class="ac-row-tools">
          <button class="ac-icon" title="复制" aria-label="复制" :disabled="copying" @click="copy([row.id])"><AccountIcon name="copy" /></button>
          <button class="ac-details" @click="detailId = row.id">详情</button>
        </div>
        <code v-if="showLine" class="profile-preview ac-mono" translate="no">{{ profileLine(row, format) || '未记录邮箱' }}</code>
      </article>
    </ProfileList>

    <ListPagination v-if="!error" :page="page" :page-size="pageSize" :total-count="total"
      :page-size-options="[20, 50, 100, 200, 500, 1000]" :custom-page-size-max="10000" unit="个账号"
      :disabled="loading" class="ac-pagination" @update:page="load($event)" @update:page-size="load(1, $event)" />
    <ProfileDetailModal v-if="detailId" :key="detailId" :id="detailId" @close="detailId = ''" />
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import ListPagination from '@/components/ai/ListPagination.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import GroupedSelectMenu from '@/components/ui/GroupedSelectMenu.vue'
import AccountAvatar from './accounts/AccountAvatar.vue'
import AccountIcon from './accounts/AccountIcon.vue'
import ProfileDetailModal from './accounts/ProfileDetailModal.vue'
import ProfileList from './accounts/ProfileList.vue'
import { authLabel, copyOptions, displayName, groupLabel, profileLine, statusOptions } from './accounts/profileView'
import { useAccountData } from './accounts/useAccountData'
import './accounts/accounts.css'

const detailId = ref('')
const {
  draft, page, pageSize, total, rows, batch, loading, error, selected, format, formatHint, showLine, copying,
  ownerOptions, groupOptions, authOptions, effectiveStatus, selectedHere, allChecked,
  apply, reset, load, toggle, togglePage, onSearch, onEnter, setStatus, copy,
} = useAccountData()
</script>

<style scoped>
.profile-filters {
  display: grid;
  grid-template-columns: minmax(292px, 1.6fr) repeat(2, minmax(0, 1fr)) minmax(204px, 1fr);
  align-items: end;
  gap: 14px 16px;
  padding-bottom: 22px;
  border-bottom: 1px solid var(--line);
}
.profile-filters > div { min-width: 0; }
.profile-filters > div > :is(span, label) { display: block; font-weight: 500; margin-bottom: 6px; }
.profile-filters span span, .profile-search label span { font-size: 12px; font-weight: 400; color: var(--hint); margin-left: 5px; }
.profile-search { grid-column: span 2; }
.profile-search .ac-search { min-height: 36px; height: auto; max-width: none; }
.profile-search textarea {
  flex: 1; min-width: 0; padding: 7px 0; line-height: 20px; resize: none; outline: none; background: none;
  field-sizing: content; min-height: 34px; max-height: 94px;
}
.profile-dates > div, .profile-actions, .profile-tools, .profile-tools > div, .profile-hint, .profile-heading, .profile-meta {
  display: flex;
  align-items: center;
  gap: 9px;
}
.profile-dates > div, .profile-tools > div:nth-child(2), .profile-count { color: var(--hint); }
.profile-dates input { flex: 1; min-width: 0; padding: 0 8px; }
.profile-filters :deep(.grouped-select-trigger), .profile-dates input, .profile-tools :deep(.grouped-select-trigger), .profile-button:not(.ac-primary) {
  height: 36px;
  font-size: 13px;
  border-radius: 9px;
  border: 1px solid var(--line);
  color: var(--ink);
  background: hsl(var(--card));
}
.profile-actions { justify-content: flex-end; }
.profile-button { height: 36px; border-radius: 9px; padding: 0 13px; display: inline-flex; justify-content: center; align-items: center; gap: 6px; white-space: nowrap; }
.profile-button:not(.ac-primary):hover:enabled { background: var(--wash); }
.profile-actions button:last-child { padding: 0; width: 36px; }
.profile-tools, .profile-tools > div, .profile-hint, .profile-heading, .profile-meta, .ac-tags { flex-wrap: wrap; }
.profile-tools, .profile-hint { justify-content: space-between; }
.profile-tools { margin-top: 18px; gap: 14px; }
.profile-tools > div { gap: 12px; }
.profile-tools label { cursor: pointer; }
.profile-tools :deep(.grouped-select-trigger), .profile-tools .profile-button { height: 32px; }
.profile-count b { color: var(--ink); font-weight: 600; }
.profile-hint { font-size: 12px; color: var(--hint); margin: 10px 0 14px; gap: 5px; overflow-wrap: anywhere; }
.profile-hint code { font-size: 11.5px; }
.profile-batch { margin-top: 16px; background: var(--selected); border-radius: 9px; padding: 12px 16px; color: var(--accent); }
.profile-batch summary { cursor: pointer; margin-top: 5px; width: fit-content; }
.profile-batch pre { max-height: 160px; margin: 6px 0 0; overflow-y: auto; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--ink); }
.profile-row {
  display: grid;
  grid-template-columns: auto auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 9px 14px;
  padding: 15px 18px;
}
.profile-row + .profile-row { border-top: 1px solid var(--line); }
.profile-row:hover { background: color-mix(in srgb, var(--wash) 55%, transparent); }
.profile-row.is-selected { background: var(--selected); }
.profile-email { text-align: left; font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.profile-email:hover { color: var(--accent); }
.profile-meta { margin-top: 5px; color: var(--hint); font-size: 12px; gap: 3px 18px; overflow-wrap: anywhere; }
.profile-meta span:first-child { display: inline-flex; align-items: center; gap: 5px; }
.profile-preview { grid-column: 3 / -1; padding: 6px 9px; background: var(--wash); color: var(--hint); border-radius: 6px; overflow-wrap: anywhere; }
.ac-tags { overflow-wrap: anywhere; }
@container (max-width: 845px) {
  .profile-filters { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
  .profile-search { grid-column: 1 / -1; }
  .profile-dates { grid-column: span 2; grid-row: 3; }
  .profile-actions { grid-column: 3 / -1; }
}
@container (max-width: 620px) {
  .profile-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 9px; padding-bottom: 15px; }
  .profile-dates, .profile-actions { grid-column: 1 / -1; grid-row: auto; }
  .profile-actions .profile-button:first-child { flex: 1; }
  .profile-tools > div { gap: 9px; font-size: 12px; }
  .profile-tools { margin-top: 14px; }
  .profile-row { grid-template-columns: auto minmax(0, 1fr) auto; gap: 8px; padding: 12px; align-items: start; }
  .profile-row :deep(.ac-avatar) { display: none; }
  .profile-row .ac-check { margin-top: 4px; }
  .profile-row .ac-row-tools { gap: 0; margin-top: -4px; }
  .profile-email { font-size: 13px; }
  .profile-heading { gap: 5px; }
  .profile-meta { gap: 3px 10px; }
  .profile-preview { grid-column: 1 / -1; }
}
@container (max-width: 410px) {
  .profile-row { grid-template-columns: auto minmax(0, 1fr); }
  .profile-main { display: contents; }
  .profile-heading { grid-column: 2; }
  .profile-meta { grid-column: 1 / -1; }
  .profile-preview { grid-row: 3; }
  .profile-row .ac-row-tools { grid-column: 1 / -1; justify-content: end; gap: 10px; margin: 0; }
  .profile-dates input { font-size: 12px; padding: 0 4px; }
}
</style>
