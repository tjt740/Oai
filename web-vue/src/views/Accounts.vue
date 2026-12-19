<template>
  <div class="relative">
    <section class="ac-surface ac-workspace" :class="{ 'ac-workspace--list': viewMode === 'list' }" aria-label="账号管理">
      <LoginProgress @view="viewLoginProgress" />
      <div class="ac-top">
        <nav class="ac-tabs" aria-label="筛选账号状态">
          <button v-for="option in statusFilterOptions" :key="option.value"
            :data-tone="option.value" :aria-pressed="statusFilter === option.value"
            @click="statusFilter = option.value">
            <i v-if="option.value !== 'all'" class="ac-dot" />
            {{ option.value === 'all' ? '全部' : option.label }}
            <span v-if="statusFilter === option.value" class="ac-total">{{ loading || listError ? '…' : accountListTotal }}</span>
          </button>
        </nav>
        <div class="ac-actions">
          <AccountBulkBar v-if="selectedCount && !listError" :selected-count="selectedCount"
            :busy="batchBusy || loading || claimBusy" :busy-label="claimBusy ? '正在更新…' : batchActionLabel"
            :items="batchMenuItems" @select="handleBatchAction" @clear="clearSelection" />
          <button type="button" class="ac-balance-refresh" :disabled="loading || !!listError || !accountListTotal || batchBusy"
            @click="openExport">
            <AccountIcon name="download" :size="15" />批量导出
          </button>
          <button class="ac-balance-refresh" :disabled="balanceRefresh.busy || balanceRefresh.rows.size > 0 || !accountAllTotal"
            title="查询全部账号的实际 API 余额，不受搜索和分页限制" @click="balanceRefresh.start()">
            <AccountIcon name="refresh" :class="{ 'animate-spin': balanceRefresh.busy }" :size="15" />
            {{ balanceRefresh.busy ? '正在刷新余额…' : '刷新全部余额' }}
          </button>
          <AccountManageMenu :items="manageMenu" @select="manage"
            :selected="selectedRows" :filters="filters"
            :copy-disabled="loading || !!listError || !pagedAccounts.length" />
          <FloatingActionMenu label="添加账号" trigger-class="ac-primary" :items="accountEntryItems"
            :disabled="importBusy" @select="handleAccountEntryAction" />
        </div>
      </div>

      <div class="ac-toolbar">
        <div class="ac-search">
          <AccountIcon name="search" :size="18" />
          <textarea v-model="keyword" aria-label="搜索账号" rows="2" spellcheck="false" autocapitalize="none"
            placeholder="搜索邮箱、Key、IP 或状态；多个邮箱可用换行、空格或逗号分隔"
            title="输入后自动查询；多个邮箱精确匹配，Shift+Enter 换行，可拖动右下角调整高度"
            @keydown.enter="onSearchEnter" @keydown.esc="keyword = ''" />
          <button v-if="keyword" class="ac-icon" aria-label="清空搜索" @click="keyword = ''">
            <AccountIcon name="close" />
          </button>
        </div>
        <AccountDirectoryFilters ref="queryTools" v-model="directoryFilters" :search-emails="filters.emails"
          @emails-applied="keyword = ''" />
        <div class="ac-claim-select" :class="{ 'ac-filtered': claimFilter !== 'all' }">
          <GroupedSelectMenu v-model="claimFilter" :options="claimOptions" aria-label="领取状态筛选" block />
        </div>
        <div class="ac-group-select">
          <GroupedSelectMenu v-model="groupFilter" :options="groupFilterOptions" aria-label="账号组筛选" block />
        </div>
        <div class="ac-sort" :class="{ 'ac-sorted': sort }">
          <GroupedSelectMenu :model-value="sort?.sort_by ?? ''" :options="accountSortOptions"
            aria-label="账号排序" @update:model-value="selectSort" />
          <button v-if="sort" type="button" class="ac-sort-direction"
            :title="sort.sort_order === 'desc' ? '切换为升序' : '切换为降序'"
            @click="sort = reverseSort(sort)">
            <AccountIcon :name="sort.sort_order" :size="15" />
            {{ sort.sort_order === 'desc' ? '降序' : '升序' }}
          </button>
        </div>
        <button v-if="hasFilters" class="ac-clear" @click="clearFilters">清空筛选</button>
        <div class="ac-view-tools">
          <div class="ac-views" role="group" aria-label="切换视图">
            <button v-for="view in views" :key="view.id" :aria-pressed="viewMode === view.id"
              :title="view.title" @click="setViewMode(view.id)">
              <AccountIcon :name="view.id" />{{ view.label }}
            </button>
          </div>
          <button class="ac-icon ac-reload" :disabled="loading || batchBusy" aria-label="刷新列表"
            title="重新加载已保存的列表记录" @click="loadData()">
            <AccountIcon name="refresh" :class="{ 'animate-spin': loading }" />
          </button>
        </div>
      </div>

      <div v-if="apiMissing || filters.emails || creationLabel" class="ac-active-filters" aria-live="polite">
        <template v-if="apiMissing">
          <span class="ac-filter-chip">
            <button type="button" class="flex items-center gap-2" :aria-label="'清除筛选：' + missingLabels[apiMissing]" @click="clearApiMissing">
              {{ missingLabels[apiMissing] }} <AccountIcon name="close" :size="14" />
            </button>
          </span>
          <span v-if="apiMissing === 'key'" class="text-sm">{{ viewMode === 'list' ? '点击操作列的「领取 Key」即可手动领取。' : '可在账号详情的「更多操作」中查看 Key 提取选项。' }}</span>
          <span v-else class="text-sm">可在账号详情中刷新余额，重新获取额度和本月用量。</span>
        </template>
        <span v-if="filters.emails" class="ac-filter-chip">
          <button type="button" @click="queryTools?.openEmails()">
            邮箱 {{ filters.emails.length }} 个<template v-if="emailMatches && !loading && !listError"> · 匹配 {{ emailMatches.matched }} 个</template>
          </button>
          <button type="button" aria-label="清除邮箱查询" @click="clearEmailSearch">
            <AccountIcon name="close" :size="14" />
          </button>
        </span>
        <button v-if="filters.emails && !loading && !listError && emailMatches?.unmatched.length"
          type="button" class="ac-clear" @click="showMissing = true">
          查看未匹配的 {{ emailMatches.unmatched.length }} 个邮箱
        </button>
        <span v-if="creationLabel" class="ac-filter-chip">
          <button type="button" @click="queryTools?.openRange()">创建时间 · {{ creationLabel }}</button>
          <button type="button" aria-label="清除创建时间" @click="directoryFilters = { emails: directoryFilters.emails }">
            <AccountIcon name="close" :size="14" />
          </button>
        </span>
      </div>

      <BalanceRefreshProgress @updated="loadData({ silentErrorToast: true })" />

      <div v-if="listError" class="ac-empty" role="alert">
        <strong>账号加载失败</strong>
        <button class="ac-clear" @click="loadData()">重试</button>
      </div>
      <PageLoadingState v-else-if="loading && !pagedAccounts.length" title="正在加载账号" />
      <div v-else-if="!pagedAccounts.length" class="ac-empty">
        <AccountIcon name="search" :size="26" />
        <strong>{{ hasFilters ? '没有匹配的账号' : '暂无账号' }}</strong>
        <button v-if="hasFilters" class="ac-clear" @click="clearFilters">清空筛选</button>
        <span v-else>通过「添加账号」手动添加或导入账号。</span>
      </div>
      <AccountResults v-else v-model:sort="sort" :items="pagedAccounts" :mode="viewMode"
        :aria-busy="loading" :inert="loading || undefined" :all-selected="allVisibleSelected" :is-selected="isSelected"
        :api-key-busy-id="apiKeyBusyId" :api-key-auto-busy-id="apiKeyAutoBusyId" :recharge-busy-id="rechargeBusyId"
        :group-label="accountGroupLabel" @toggle="toggleSelect" @toggle-all="toggleSelectAllVisible"
        @filter="groupFilter = $event" @edit="openEditModal" @copy="copyAccountField"
        @copy-token="copyAccountToken" @extract="extractOpenAIAPIKey" @auto="toggleOpenAIAPIKeyAuto"
        @recharge="queryRechargeInfo" />

      <ListPagination v-if="!listError" v-model:page="currentPage" v-model:page-size="pageSize" class="ac-pagination"
        :total-count="accountListTotal" :page-size-options="pageSizeOptions" :custom-page-size-max="maxPageSize"
        unit="个账号" :disabled="loading" />
    </section>

    <ModalShell :open="showMissing" max-width="29rem" close-on-backdrop @close="showMissing = false">
      <ModalHeader title="未匹配的邮箱" subtitle="这些邮箱在当前筛选范围内没有匹配的账号。" @close="showMissing = false" />
      <ModalBody>
        <textarea readonly rows="8" class="ui-textarea-sm font-mono" aria-label="未匹配的邮箱"
          :value="missingEmails" @keydown.esc="showMissing = false" />
      </ModalBody>
      <ModalFooter>
        <Button size="sm" variant="outline" @click="showMissing = false">关闭</Button>
        <Button size="sm" variant="primary" :disabled="!missingEmails" @click="copyAccountField(missingEmails, '未匹配邮箱')">复制邮箱</Button>
      </ModalFooter>
    </ModalShell>
    <AccountExport v-if="exportRequest" v-bind="exportRequest" @close="exportRequest = null" />

    <ModalShell :open="showLoginDetails" max-width="68rem" placement="end" :z-index="125"
      panel-class="flex h-[calc(100dvh-32px)] max-h-[calc(100dvh-32px)] flex-col"
      @close="showLoginDetails = false">
      <ModalHeader title="本批账号详情" :show-close="false">
        <template #actions>
          <button type="button" class="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted"
            aria-label="关闭" @click="showLoginDetails = false">
            <AccountIcon name="close" :size="16" />
          </button>
        </template>
      </ModalHeader>
      <div class="ac-surface scrollbar-slim flex-1 overflow-y-auto p-4">
        <template v-if="activeLoginTask">
          <LoginProgress detail @view="loginDetailFilter = $event" />
          <LoginAccountDetails v-model:filter="loginDetailFilter" :task="activeLoginTask" />
          <button v-if="activeLoginTask.items.some(item => item.result?.import_error)" type="button"
            class="ac-clear mt-3" :disabled="batchLoginStore.importBusy" @click="batchLoginStore.retryImport()">
            {{ batchLoginStore.importBusy ? '正在保存…' : '重试保存未导入账号' }}
          </button>
        </template>
        <p v-else class="text-muted-foreground">当前任务已结束或过期</p>
      </div>
    </ModalShell>

    <ModalShell
      :open="showBatchLoginDrawer"
      :keep-mounted="batchLoginMounted"
      max-width="68rem"
      :z-index="125"
      align="start"
      placement="end"
      panel-class="flex h-[calc(100dvh-32px)] max-h-[calc(100dvh-32px)] flex-col"
      @close="closeBatchLoginDrawer"
    >
      <ModalHeader
        title="批量协议登录"
        :subtitle="batchLoginBusy ? '关闭抽屉后继续处理，可随时查看进度。' : ''"
        :show-close="false"
      >
        <template #actions>
          <button type="button" class="flex h-8 w-8 items-center justify-center rounded-lg hover:bg-muted"
            aria-label="关闭" @click="closeBatchLoginDrawer">
            <AccountIcon name="close" :size="18" />
          </button>
        </template>
      </ModalHeader>
      <div class="scrollbar-slim min-h-0 flex-1 overflow-y-auto px-4 scroll-pb-36 sm:px-6">
        <BatchLogin
          v-if="batchLoginMounted"
          @imported="handleBatchLoginImported"
        />
      </div>
    </ModalShell>

    <ModalShell :open="showModal" max-width="44rem" :z-index="120">
            <ModalHeader :title="editingId ? '编辑账号' : '添加账号'" :bordered="false" compact @close="closeModal" />

            <ModalBody density="compact" class="space-y-3">
                <FormSection title="基础信息" surface="plain">
                  <div class="grid grid-cols-1 gap-2.5 md:grid-cols-4">
                    <label v-if="editingId" class="text-xs md:col-span-2">
                      <span class="ui-field-label">账号 ID</span>
                      <Input :model-value="form.id" disabled block />
                    </label>
                    <label class="text-xs">
                      <span class="ui-field-label">类型</span>
                      <Input
                        :model-value="form.type"
                        block
                        placeholder="free / Plus / Pro"
                        @update:model-value="form.type = $event.trim()"
                      />
                    </label>
                    <div class="text-xs">
                      <span class="ui-field-label">状态</span>
                      <GroupedSelectMenu
                        v-model="form.status"
                        :options="[...accountStatusOptions]"
                        placeholder="状态"
                        selected-indicator="none"
                        aria-label="账号状态"
                        block
                      />
                    </div>
                  </div>
                </FormSection>

                <FormSection surface="plain">
                  <label class="block text-xs">
                    <span class="ui-field-label">Access Token（必填）</span>
                    <textarea
                      v-model.trim="form.access_token"
                      rows="3"
                      class="ui-textarea-sm font-mono"
                      placeholder="粘贴完整 access token"
                      :disabled="!!editingId"
                    ></textarea>
                  </label>
                </FormSection>

                <FormSection title="调度属性" surface="plain">
                  <div class="grid grid-cols-1 gap-2 md:grid-cols-2">
                    <label class="text-xs">
                      <span class="ui-field-label">来源</span>
                      <Input
                        :model-value="form.source_type"
                        block
                        placeholder="web / oauth_login / codex"
                        @update:model-value="form.source_type = $event.trim()"
                      />
                    </label>
                    <label class="text-xs">
                      <span class="ui-field-label">账号组</span>
                      <GroupedSelectMenu
                        v-model="form.group_id"
                        :options="accountGroupOptions"
                        :disabled="accountGroupsLoading"
                        aria-label="账号组"
                        selected-indicator="none"
                        block
                      />
                    </label>
                    <div class="space-y-2 text-xs md:col-span-2">
                      <div class="grid grid-cols-1 gap-2 md:grid-cols-[11rem_minmax(0,1fr)]">
                        <label>
                          <span class="ui-field-label">代理模式</span>
                          <GroupedSelectMenu
                            :model-value="proxyMode"
                            :options="[...accountProxyModeOptions]"
                            aria-label="代理模式"
                            selected-indicator="none"
                            block
                            @update:model-value="setProxyMode(String($event))"
                          />
                        </label>

                        <label v-if="proxyMode === 'group'">
                          <span class="ui-field-label">代理组（多节点）</span>
                          <GroupedSelectMenu
                            :model-value="selectedProxyGroupId"
                            :options="proxyGroupOptions"
                            :disabled="accountGroupsLoading"
                            aria-label="代理组"
                            selected-indicator="none"
                            block
                            @update:model-value="selectProxyGroup(String($event))"
                          />
                        </label>

                        <label v-else-if="proxyMode === 'custom'">
                          <span class="ui-field-label">自定义代理</span>
                          <Input
                            :model-value="customProxyInput"
                            block
                            root-class="font-mono"
                            :placeholder="SOCKS5_PLACEHOLDER"
                            @update:model-value="setCustomProxyInput"
                          />
                        </label>

                        <SurfaceBox v-else tone="muted" dashed density="compact" class="flex min-h-[3.25rem] items-center">
                          {{ proxyMode === 'direct' ? '该账号强制直连，不读取账号组或默认出口。' : '该账号不单独指定代理，会按账号组代理、默认出口顺序回退。' }}
                        </SurfaceBox>
                      </div>

                      <SurfaceBox tone="muted" density="compact" class="flex flex-wrap items-center justify-between gap-2">
                        <div class="min-w-0">
                          <span class="ui-field-label">当前代理</span>
                          <p class="mt-1 max-w-full truncate text-xs text-foreground" :title="accountProxyPreview">{{ accountProxyPreview }}</p>
                        </div>
                        <div class="flex flex-wrap items-center gap-2">
                          <Button
                            v-if="proxyMode === 'group'"
                            size="xs"
                            variant="outline"
                            root-class="min-w-24 justify-center"
                            :disabled="accountGroupsLoading"
                            @click="loadAccountGroups()"
                          >
                            {{ accountGroupsLoading ? '刷新中...' : '刷新代理组' }}
                          </Button>
                          <Button
                            v-if="proxyMode !== 'direct'"
                            size="xs"
                            variant="outline"
                            root-class="min-w-24 justify-center"
                            :disabled="proxyTesting || accountGroupsLoading"
                            @click="testAccountProxy"
                          >
                            {{ proxyTesting ? '测试中...' : '测试当前代理' }}
                          </Button>
                          <span v-else class="text-[11px] text-muted-foreground">直连模式无需测试出口</span>
                        </div>
                      </SurfaceBox>
                    </div>
                  </div>
                </FormSection>
                <FormSection title="登录网络记录" surface="plain">
                  <div class="grid grid-cols-1 gap-2 md:grid-cols-2">
                    <label class="text-xs">
                      <span class="ui-field-label">登录出口 IP</span>
                      <Input v-model="form.login_ip" block placeholder="IPv4 或 IPv6 地址" />
                    </label>
                    <label class="text-xs">
                      <span class="ui-field-label">登录时的 SOCKS5</span>
                      <Input v-model="form.login_socks5" block placeholder="主机:端口" />
                    </label>
                  </div>
                  <span class="text-xs text-muted-foreground">仅用于记录，留空表示未知。请勿填写代理用户名和密码。</span>
                </FormSection>
            </ModalBody>

            <ModalFooter :bordered="false">
              <Button size="xs" variant="primary" root-class="min-w-14 justify-center" :disabled="saving" @click="saveAccount">
                {{ saving ? '保存中...' : '保存' }}
              </Button>
            </ModalFooter>
    </ModalShell>

    <ModalShell :open="showAccountGroupsModal" max-width="58rem" :z-index="130">
            <ModalHeader
              title="账号组管理"
              subtitle="先创建账号组，再在账号列表勾选账号批量绑定。"
              :close-disabled="accountGroupSaving"
              compact
              @close="closeAccountGroupsModal"
            />

            <div class="grid grid-cols-1 gap-0 md:grid-cols-[18rem_1fr]">
              <div class="border-b border-border bg-muted/20 p-4 md:border-b-0 md:border-r">
                <div class="space-y-3">
                  <p class="text-sm font-medium text-foreground">
                    {{ editingAccountGroupId ? '编辑账号组' : '新建账号组' }}
                  </p>

                  <label class="block text-xs">
                    <span class="ui-field-label">账号组名称</span>
                    <Input
                      :model-value="accountGroupForm.name"
                      block
                      placeholder="高额度账号 / Codex / 手动 Token"
                      @update:model-value="accountGroupForm.name = $event.trim()"
                    />
                  </label>

                  <div class="space-y-2 text-xs">
                    <label class="block">
                      <span class="ui-field-label">默认出口</span>
                      <GroupedSelectMenu
                        :model-value="accountGroupProxyMode"
                        :options="[...accountProxyModeOptions]"
                        aria-label="账号组默认代理模式"
                        selected-indicator="none"
                        block
                        @update:model-value="setAccountGroupProxyMode(String($event))"
                      />
                    </label>

                    <label v-if="accountGroupProxyMode === 'group'" class="block">
                      <span class="ui-field-label">代理组（多节点）</span>
                      <GroupedSelectMenu
                        :model-value="selectedAccountGroupProxyGroupId"
                        :options="accountGroupProxyOptions"
                        :disabled="accountGroupsLoading"
                        aria-label="账号组默认代理组"
                        selected-indicator="none"
                        block
                        @update:model-value="selectAccountGroupProxyGroup(String($event))"
                      />
                    </label>

                    <label v-else-if="accountGroupProxyMode === 'custom'" class="block">
                      <span class="ui-field-label">自定义代理</span>
                      <Input
                        :model-value="accountGroupCustomProxyInput"
                        block
                        root-class="font-mono"
                        :placeholder="SOCKS5_PLACEHOLDER"
                        @update:model-value="setAccountGroupCustomProxyInput"
                      />
                    </label>

                    <SurfaceBox v-else tone="muted" dashed density="compact" class="min-h-[2.75rem]">
                      {{ accountGroupProxyMode === 'direct' ? '该账号组强制直连，组内账号不会回退默认出口。' : '账号组不单独指定代理，组内账号会继续回退默认出口。' }}
                    </SurfaceBox>

                    <SurfaceBox tone="muted" density="compact">
                      <span class="ui-field-label">当前代理</span>
                      <p class="mt-1 truncate text-xs text-foreground" :title="accountGroupProxyPreview">{{ accountGroupProxyPreview }}</p>
                    </SurfaceBox>
                  </div>

                  <SurfaceBox tag="label" density="compact" class="flex items-center gap-2">
                    <Checkbox
                      :model-value="accountGroupForm.enabled"
                      @update:model-value="accountGroupForm.enabled = Boolean($event)"
                    />
                    启用账号组
                  </SurfaceBox>

                  <label class="block text-xs">
                    <span class="ui-field-label">备注</span>
                    <textarea
                      v-model.trim="accountGroupForm.notes"
                      rows="3"
                      class="ui-textarea-sm"
                      placeholder="例如：高额度账号默认走香港代理池"
                    ></textarea>
                  </label>

                  <Button size="sm" variant="primary" root-class="w-full justify-center" :disabled="accountGroupSaving" @click="saveAccountGroup">
                    {{ accountGroupSaving ? '保存中...' : editingAccountGroupId ? '保存账号组' : '创建账号组' }}
                  </Button>
                </div>
              </div>

              <div class="max-h-[32rem] overflow-y-auto p-4">
                <StateBlock v-if="accountGroupRows.length === 0" dashed>
                  还没有账号组。先在左侧创建，比如高额度账号、Codex、手动 Token。
                </StateBlock>

                <div v-else class="space-y-2">
                  <InfoCard
                    v-for="group in accountGroupRows"
                    :key="group.id"
                    tag="article"
                    density="compact"
                  >
                    <div class="flex flex-wrap items-start justify-between gap-3">
                      <div class="min-w-0">
                        <div class="flex flex-wrap items-center gap-2">
                          <p class="font-medium text-foreground">{{ group.name }}</p>
                          <StateBadge :tone="group.enabled ? 'success' : 'muted'" size="xs">
                            {{ group.enabled ? '启用' : '停用' }}
                          </StateBadge>
                        </div>
                        <p class="mt-1 text-xs text-muted-foreground">
                          {{ group.account_count }} 个账号 · 默认出口：{{ group.proxy_label }}
                        </p>
                        <p v-if="group.notes" class="mt-1 line-clamp-2 text-xs text-muted-foreground">{{ group.notes }}</p>
                      </div>

                      <div class="flex shrink-0 items-center gap-2">
                        <Button size="xs" variant="outline" :disabled="accountGroupSaving" @click="editAccountGroup(group.raw)">
                          编辑
                        </Button>
                        <Button size="xs" variant="outline" root-class="text-rose-600" :disabled="accountGroupSaving" @click="deleteAccountGroup(group.raw)">
                          删除
                        </Button>
                      </div>
                    </div>
                  </InfoCard>
                </div>
              </div>
            </div>
    </ModalShell>

    <ModalShell :open="showImportModal" max-width="58rem" :z-index="120">
            <ModalHeader title="导入账号" :close-disabled="importBusy" compact @close="closeImportModal" />

            <div class="grid grid-cols-1 gap-0 md:grid-cols-[15rem_1fr]">
              <div class="border-b border-border bg-muted/20 p-3 md:border-b-0 md:border-r">
                <div class="space-y-1">
                  <button
                    v-for="option in importModeOptions"
                    :key="option.value"
                    type="button"
                    class="w-full rounded-xl px-3 py-2 text-left text-sm transition-colors"
                    :class="importMode === option.value ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-card hover:text-foreground'"
                    :disabled="importBusy"
                    @click="setImportMode(option.value)"
                  >
                    {{ option.label }}
                  </button>
                </div>
              </div>

              <div class="min-h-[26rem] p-4">
                <div v-if="importMode === 'oauth_login'" class="space-y-3">
                  <ImportModePanel
                    title="OAuth 登录已有账号（带自动刷新）"
                    description="用浏览器登录自己的 ChatGPT 账号，回填 callback URL 后导入 refresh_token。"
                  />
                  <div class="grid grid-cols-1 gap-3">
                    <label class="block text-xs">
                      <span class="ui-field-label">账号邮箱（可选）</span>
                      <Input
                        :model-value="oauthEmailHint"
                        type="email"
                        block
                        placeholder="name@example.com"
                        :disabled="importBusy"
                        @update:model-value="oauthEmailHint = $event.trim()"
                      />
                    </label>

                    <div class="flex flex-wrap gap-2">
                      <Button size="xs" variant="primary" :disabled="importBusy" @click="startOAuthLogin">
                        {{ oauthAuthorizeUrl ? '重新生成授权链接' : '生成并打开授权页面' }}
                      </Button>
                      <Button v-if="oauthAuthorizeUrl" size="xs" variant="outline" :disabled="importBusy" @click="openOAuthAuthorizeUrl">
                        打开授权页面
                      </Button>
                      <Button v-if="oauthAuthorizeUrl" size="xs" variant="outline" :disabled="importBusy" @click="copyOAuthAuthorizeUrl">
                        复制授权链接
                      </Button>
                    </div>

                    <SurfaceBox v-if="oauthAuthorizeUrl" tone="muted" density="compact" wrap>
                      授权链接已生成。登录完成后，把浏览器最终跳转到的 callback URL 粘贴到下方。
                      <span v-if="oauthRedirectUriPrefix">目标地址：{{ oauthRedirectUriPrefix }}</span>
                    </SurfaceBox>

                    <label class="block text-xs">
                      <span class="ui-field-label">Callback URL / Code</span>
                      <textarea
                        v-model.trim="oauthCallbackText"
                        rows="5"
                        class="ui-textarea-sm font-mono"
                        placeholder="粘贴完整 callback URL，或只粘贴 code"
                        :disabled="importBusy || !oauthSessionId"
                      ></textarea>
                    </label>

                    <div class="flex justify-end">
                      <Button
                        size="xs"
                        variant="primary"
                        :disabled="importBusy || !oauthSessionId || !oauthCallbackText.trim()"
                        @click="finishOAuthLogin"
                      >
                        {{ importBusy ? '导入中...' : '完成导入' }}
                      </Button>
                    </div>
                  </div>
                </div>

                <div v-else-if="importMode === 'access_token'" class="space-y-3">
                  <ImportModePanel
                    title="导入 Access Token"
                    description="支持直接粘贴，一行一个；也支持从 TXT 文件读取，一行一个。"
                  />
                  <textarea
                    v-model.trim="manualTokenText"
                    rows="10"
                    class="ui-textarea-sm font-mono"
                    placeholder="一行一个 access token"
                  ></textarea>
                  <div class="flex flex-wrap justify-end gap-2">
                    <Button size="xs" variant="outline" :disabled="importBusy" @click="openManualTokenFile">
                      读取 TXT 文件
                    </Button>
                    <Button size="xs" variant="primary" :disabled="importBusy || !manualTokenText.trim()" @click="importManualTokenText">
                      {{ importBusy ? '导入中...' : '开始导入' }}
                    </Button>
                  </div>
                </div>

                <div v-else-if="importMode === 'session_json'" class="space-y-3">
                  <ImportModePanel
                    title="导入 Session JSON"
                    description="从 chatgpt.com 的 session 接口复制完整 JSON，自动提取 accessToken。"
                  />
                  <textarea v-model.trim="sessionJsonText" rows="12" class="ui-textarea-sm font-mono" placeholder="粘贴完整 session JSON"></textarea>
                  <div class="flex justify-end">
                    <Button size="xs" variant="primary" :disabled="importBusy || !sessionJsonText.trim()" @click="importSessionJson">
                      {{ importBusy ? '导入中...' : '开始导入' }}
                    </Button>
                  </div>
                </div>
              </div>
            </div>
    </ModalShell>

    <ModalShell :open="showRefreshProgress" max-width="34rem" :z-index="140">
          <ModalHeader
            :title="refreshProgressTitle || '刷新账号信息'"
            :close-disabled="batchBusy && !refreshProgress?.done"
            compact
            @close="closeRefreshProgress"
          >
            <template #actions>
              <Button
                v-if="canStopRefreshProgress"
                size="xs"
                variant="outline"
                root-class="min-w-14 justify-center text-amber-600"
                :disabled="bulkStopRequested"
                @click="requestStopRefreshProgress"
              >
                {{ bulkStopRequested ? '停止中...' : '停止' }}
              </Button>
            </template>
          </ModalHeader>
          <div class="space-y-4 px-5 py-4">
            <div class="flex items-center justify-between text-xs text-muted-foreground">
              <span>{{ refreshProgress?.processed || 0 }} / {{ refreshProgress?.total || 0 }}</span>
              <span>{{ refreshProgressPercent }}%</span>
            </div>
            <ProgressBar :value="refreshProgressPercent" aria-label="账号刷新进度" />
            <MetricStrip :items="refreshProgressItems" columns-class="grid-cols-2" density="compact" />
            <SurfaceBox v-if="refreshProgress?.error" tag="p" tone="danger" density="compact">
              {{ refreshProgress.error }}
            </SurfaceBox>
          </div>
    </ModalShell>

    <ModalShell :open="Boolean(rechargeResult)" max-width="40rem" :z-index="150" close-on-backdrop @close="closeRechargeModal">
      <ModalHeader title="充值时间" :subtitle="`${rechargeAccount} · 仅统计已支付账单，时间按北京时间显示。`" compact
        @close="closeRechargeModal" />
      <ModalBody density="compact" class="space-y-4">
        <div class="grid grid-cols-1 gap-3 md:grid-cols-2">
          <SurfaceBox v-for="section in rechargeSections" :key="section.key" tone="muted" density="compact">
            <p class="text-xs text-muted-foreground">{{ section.label }}</p>
            <template v-if="section.record">
              <p class="mt-2 font-medium text-foreground">{{ section.record.product }}</p>
              <p class="mt-1 text-sm tabular-nums text-foreground">{{ formatRechargeTime(section.record.paid_at) }}</p>
              <p v-if="section.record.amount_text" class="mt-2 text-sm text-muted-foreground">
                支付金额：{{ section.record.amount_text }}
              </p>
            </template>
            <p v-else class="mt-3 text-sm text-muted-foreground">暂未查到已支付记录</p>
          </SurfaceBox>
        </div>
        <p v-if="rechargeResult" class="text-xs text-muted-foreground">
          <span class="block mb-2">{{ subscriptionValidityText(rechargeResult) }}</span>
          查询时间：{{ formatRechargeTime(rechargeResult.checked_at) }}
        </p>
      </ModalBody>
      <ModalFooter :bordered="false">
        <Button size="sm" variant="primary" @click="closeRechargeModal">关闭</Button>
      </ModalFooter>
    </ModalShell>

    <ModalShell
      :open="Boolean(headlessLoginAccount)"
      max-width="38rem"
      :z-index="150"
      close-on-backdrop
      @close="closeHeadlessLogin"
    >
      <ModalHeader
        :title="headlessEnableAuto ? '无头登录并开启自动提取' : '无头登录并提取 Key'"
        :subtitle="`${headlessLoginAccount?.email || ''} · 全程使用协议请求，不打开浏览器。`"
        :close-disabled="Boolean(apiKeyBusyId)"
        compact
        @close="closeHeadlessLogin"
      />
      <ModalBody density="compact" class="space-y-4">
        <SurfaceBox tone="muted" density="compact" wrap>
          登录信息仅用于本次获取 Platform 授权，不会保存。{{ headlessEnableAuto ? '登录后先核验账单，订阅付款满 7 天且仍有效时自动提取 Key 并查询额度。' : '本次将立即手动提取 API Key 并查询额度。' }}
        </SurfaceBox>
        <div class="grid grid-cols-1 gap-3 md:grid-cols-2">
          <label class="block text-xs">
            <span class="ui-field-label">账号密码</span>
            <Input v-model="headlessLoginForm.password" block type="password" autocomplete="off"
              placeholder="密码和收码 API 至少填写一个" :disabled="Boolean(apiKeyBusyId)" />
          </label>
          <label class="block text-xs">
            <span class="ui-field-label">TOTP 密钥（可选）</span>
            <Input v-model.trim="headlessLoginForm.totp_secret" block type="password" autocomplete="off"
              placeholder="需要身份验证器时填写" :disabled="Boolean(apiKeyBusyId)" />
          </label>
          <label class="block text-xs md:col-span-2">
            <span class="ui-field-label">收码 API（可选）</span>
            <Input v-model.trim="headlessLoginForm.otp_url" block type="password" autocomplete="off"
              placeholder="无密码登录或需要邮箱验证码时填写" :disabled="Boolean(apiKeyBusyId)" />
          </label>
          <label class="block text-xs md:col-span-2">
            <span class="ui-field-label">登录代理（可选）</span>
            <Input v-model.trim="headlessLoginForm.proxy" block autocomplete="off"
              :placeholder="SOCKS5_PLACEHOLDER" :disabled="Boolean(apiKeyBusyId)" />
            <span class="mt-1 block text-muted-foreground">支持 HTTP、SOCKS5；建议使用该账号上次登录的网络。</span>
          </label>
        </div>
      </ModalBody>
      <ModalFooter :bordered="false">
        <Button size="sm" variant="outline" :disabled="Boolean(apiKeyBusyId)" @click="closeHeadlessLogin">取消</Button>
        <Button size="sm" variant="primary"
          :disabled="Boolean(apiKeyBusyId) || (!headlessLoginForm.password.trim() && !headlessLoginForm.otp_url.trim())"
          @click="startHeadlessLogin">
          {{ apiKeyBusyId ? '正在处理…' : headlessEnableAuto ? '登录并开启自动提取' : '开始登录并提取' }}
        </Button>
      </ModalFooter>
    </ModalShell>

    <ModalShell
      :open="Boolean(createdAPIKey)"
      max-width="42rem"
      :z-index="150"
      close-on-backdrop
      @close="closeCreatedAPIKeyModal"
    >
      <ModalHeader
        title="API Key 创建成功"
        :subtitle="`${createdAPIKeyAccount} · 完整密钥只在本次显示，请立即复制保存。`"
        compact
        @close="closeCreatedAPIKeyModal"
      />
      <ModalBody density="compact" class="space-y-4">
        <textarea
          :value="createdAPIKey"
          readonly
          aria-label="完整 OpenAI API Key"
          class="min-h-28 w-full resize-none rounded-lg border border-border bg-muted/30 p-3 font-mono text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
          @focus="($event.target as HTMLTextAreaElement).select()"
        />
        <SurfaceBox v-if="createdAPIKeyWarning" tone="muted" density="compact" wrap>
          Key 已保存，但余额刷新失败：{{ createdAPIKeyWarning }}
        </SurfaceBox>
      </ModalBody>
      <ModalFooter :bordered="false">
        <Button size="sm" variant="outline" @click="closeCreatedAPIKeyModal">我已保存</Button>
        <Button size="sm" variant="primary" @click="copyCreatedAPIKey">复制完整 Key</Button>
      </ModalFooter>
    </ModalShell>

    <input ref="manualTokenFileInputRef" type="file" accept=".txt,text/plain" class="hidden" @change="handleManualTokenFileChange" />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button, Checkbox, Input } from 'nanocat-ui'
import AccountBulkBar from '@/components/ai/AccountBulkBar.vue'
import FloatingActionMenu from '@/components/ai/FloatingActionMenu.vue'
import FormSection from '@/components/ai/FormSection.vue'
import ImportModePanel from '@/components/ai/ImportModePanel.vue'
import InfoCard from '@/components/ai/InfoCard.vue'
import ListPagination from '@/components/ai/ListPagination.vue'
import MetricStrip from '@/components/ai/MetricStrip.vue'
import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalShell from '@/components/ai/ModalShell.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import ProgressBar from '@/components/ai/ProgressBar.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import StateBlock from '@/components/ai/StateBlock.vue'
import SurfaceBox from '@/components/ai/SurfaceBox.vue'
import GroupedSelectMenu from '@/components/ui/GroupedSelectMenu.vue'
import { accountsApi, type Account, type OpenAIHeadlessLoginCredentials, type RechargeInfo } from '@/api/accounts'
import AccountResults from './accounts/AccountResults.vue'
import { subscriptionValidityText } from './accounts/viewUtils'
import { claimOptions, provideClaimActions } from './accounts/accountClaims'
import AccountDirectoryFilters from './accounts/AccountDirectoryFilters.vue'
import AccountExport from './accounts/AccountExport.vue'
import { parseEmails, rangeLabel, searchEmails } from './accounts/directoryFilters'
import AccountIcon from './accounts/AccountIcon.vue'
import AccountManageMenu from './accounts/AccountManageMenu.vue'
import BatchLogin from './BatchLogin.vue'
import LoginProgress from './accounts/LoginProgress.vue'
import LoginAccountDetails from './accounts/LoginAccountDetails.vue'
import type { Filter as BatchDetailFilter } from './accounts/batchDetails'
import BalanceRefreshProgress from './accounts/BalanceRefreshProgress.vue'
import { useBalanceRefreshStore } from '@/stores/balanceRefresh'
import { useBatchLoginStore } from '@/stores/batchLogin'
import { storeToRefs } from 'pinia'
import './accounts/accounts.css'
import { useAccountsPage } from './accounts/useAccountsPage'
import { accountSortOptions, initialSort, isSortField, reverseSort } from './accounts/accountSort'
import { useAccountActionMenuRuntime } from './accounts/accountActionMenuRuntime'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { SOCKS5_PLACEHOLDER } from '@/lib/proxyDisplay'
import {
  accountGroupLabel as buildAccountGroupLabel,
  accountGroupNameMap as buildAccountGroupNameMap,
  buildAccountGroupRows,
  buildAccountProgressMetricItems,
} from './accounts/viewUtils'

defineOptions({ name: 'Accounts' })

const router = useRouter()
const route = useRoute()
const missingLabels = {
  key: '未配置 Key',
  balance: '未获取余额',
  total_granted: '未获取总额度',
  total_used: '未获取本月用量',
}
const apiMissing = computed(() => {
  const field = route.query.api_missing
  return typeof field === 'string' && Object.hasOwn(missingLabels, field) ? field as keyof typeof missingLabels : undefined
})

const toast = useToast()
const balanceRefresh = useBalanceRefreshStore()
const apiKeyBusyId = ref('')
const apiKeyAutoBusyId = ref('')
const rechargeBusyId = ref('')
const rechargeResult = ref<RechargeInfo | null>(null)
const rechargeAccount = ref('')
const createdAPIKey = ref('')
const createdAPIKeyAccount = ref('')
const createdAPIKeyWarning = ref('')
const headlessLoginAccount = ref<Account | null>(null)
const headlessEnableAuto = ref(false)
const headlessLoginForm = ref<OpenAIHeadlessLoginCredentials>({
  password: '',
  totp_secret: '',
  otp_url: '',
  proxy: '',
})
const {
  loading,
  listError,
  saving,
  showModal,
  filters,
  directoryFilters,
  emailMatches,
  keyword,
  statusFilter,
  groupFilter,
  claimFilter,
  sort,
  statusFilterOptions,
  groupFilterOptions,
  editingId,
  accountListTotal,
  accountAllTotal,
  selectedCount,
  allVisibleSelected,
  currentPage,
  pageSize,
  pageSizeOptions,
  maxPageSize,
  batchBusy,
  batchActionLabel,
  viewMode,
  importBusy,
  showImportModal,
  importMode,
  importModeOptions,
  oauthEmailHint,
  oauthCallbackText,
  oauthSessionId,
  oauthAuthorizeUrl,
  oauthRedirectUriPrefix,
  manualTokenText,
  sessionJsonText,
  accountGroups,
  proxyGroups,
  accountGroupsLoading,
  showAccountGroupsModal,
  accountGroupSaving,
  editingAccountGroupId,
  accountGroupForm,
  accountGroupOptions,
  accountGroupProxyOptions,
  bindAccountGroupOptions,
  selectedBindGroupId,
  proxyTesting,
  proxyMode,
  accountGroupProxyMode,
  accountProxyModeOptions,
  proxyGroupOptions,
  selectedProxyGroupId,
  customProxyInput,
  selectedAccountGroupProxyGroupId,
  accountGroupCustomProxyInput,
  accountProxyPreview,
  accountGroupProxyPreview,
  showRefreshProgress,
  refreshProgressTitle,
  refreshProgress,
  refreshProgressPercent,
  refreshProgressMetricLabel,
  refreshProgressMetricValue,
  refreshProgressStatusText,
  canStopRefreshProgress,
  bulkStopRequested,
  accountStatusOptions,
  form,
  pagedAccounts,
  loadData,
  loadAccountGroups,
  setViewMode,
  isSelected,
  toggleSelect,
  clearSelection,
  toggleSelectAllVisible,
  setImportMode,
  openImportModal,
  closeImportModal,
  testAccountProxy,
  openAccountGroupsModal,
  closeAccountGroupsModal,
  editAccountGroup,
  saveAccountGroup,
  deleteAccountGroup,
  setProxyMode,
  selectProxyGroup,
  setCustomProxyInput,
  setAccountGroupProxyMode,
  selectAccountGroupProxyGroup,
  setAccountGroupCustomProxyInput,
  importManualTokenText,
  importTokenTextFile,
  importSessionJson,
  startOAuthLogin,
  openOAuthAuthorizeUrl,
  copyOAuthAuthorizeUrl,
  finishOAuthLogin,
  refreshAllAccounts,
  requestStopRefreshProgress,
  closeRefreshProgress,
  copyAccountToken,
  openCreateModal,
  openEditModal,
  closeModal,
  saveAccount,
  runBulkAction,
  bindSelectedAccountsToGroup,
} = useAccountsPage(apiMissing)

const showBatchLoginDrawer = ref(false)
const batchLoginStore = useBatchLoginStore()
const { busy: batchLoginBusy, task: activeLoginTask } = storeToRefs(batchLoginStore)
const showLoginDetails = ref(false)
const loginDetailFilter = ref<BatchDetailFilter>('all')
const batchLoginMounted = ref(false)
function viewLoginProgress(filter: typeof loginDetailFilter.value) {
  loginDetailFilter.value = filter
  showLoginDetails.value = true
}

function openBatchLoginDrawer() {
  batchLoginMounted.value = true
  showBatchLoginDrawer.value = true
}

function closeBatchLoginDrawer() {
  showBatchLoginDrawer.value = false
  if (route.query.drawer === 'protocol-login') {
    const query = { ...route.query }
    delete query.drawer
    void router.replace({ query })
  }
}

// Return to the list only when this drawer leaves its creation screen.
// Opening an existing batch or restoring it on page load must keep the drawer open.
watch(
  [showBatchLoginDrawer, batchLoginBusy, () => activeLoginTask.value?.id],
  ([open, , id], [wasOpen, wasBusy, previousId]) => {
    if (wasBusy && !previousId && id) {
      if (open && wasOpen) closeBatchLoginDrawer()
    }
  },
)

function handleBatchLoginImported() {
  void loadData({ silentErrorToast: true })
}

watch(
  [() => activeLoginTask.value?.id, () => activeLoginTask.value?.items.filter(item => item.result?.imported).length ?? 0],
  ([, count]) => { if (count) void loadData({ silentErrorToast: true }) },
)

function handleBatchLoginEscape(event: KeyboardEvent) {
  if (event.key === 'Escape' && showLoginDetails.value) {
    showLoginDetails.value = false
    return
  }
  if (event.key === 'Escape' && showBatchLoginDrawer.value) {
    closeBatchLoginDrawer()
  }
}

watch(() => route.query.drawer, (drawer) => {
  if (drawer === 'protocol-login') openBatchLoginDrawer()
}, { immediate: true })

onMounted(() => {
  window.addEventListener('keydown', handleBatchLoginEscape)
  void batchLoginStore.sync(true)
})
onBeforeUnmount(() => window.removeEventListener('keydown', handleBatchLoginEscape))

const manualTokenFileInputRef = ref<HTMLInputElement | null>(null)
const accountGroupNameMap = computed(() => buildAccountGroupNameMap(accountGroups.value))

const accountGroupRows = computed(() => buildAccountGroupRows(accountGroups.value, proxyGroups.value))

function accountGroupLabel(groupId: string | undefined) {
  return buildAccountGroupLabel(groupId, accountGroupNameMap.value)
}

const views = [
  { id: 'list', label: '列表', title: '精简列表' },
  { id: 'split', label: '分栏', title: '分栏查看详情' },
  { id: 'cards', label: '看板', title: '按状态查看本页账号' },
] as const

const queryTools = ref<InstanceType<typeof AccountDirectoryFilters>>()
const showMissing = ref(false)
const missingEmails = computed(() => emailMatches.value?.unmatched.join('\n') || '')
const creationLabel = computed(() => rangeLabel(directoryFilters.value))
const hasFilters = computed(() => Boolean(apiMissing.value || keyword.value.trim() || directoryFilters.value.emails || creationLabel.value)
  || statusFilter.value !== 'all' || groupFilter.value !== 'all' || claimFilter.value !== 'all')
const { claimBusy, setBatchClaimed } = provideClaimActions(loadData, clearSelection)
const selectedRows = computed(() => pagedAccounts.value.filter(row => isSelected(row.id)))
const exportRequest = ref<{ filters: typeof filters.value; selected: string[]; total: number } | null>(null)

function openExport() {
  if (loading.value || listError.value || !accountListTotal.value) return
  exportRequest.value = {
    filters: filters.value,
    selected: selectedRows.value.map(row => row.profile_id),
    total: accountListTotal.value,
  }
}

function onSearchEnter(event: KeyboardEvent) {
  if (event.shiftKey || event.isComposing) return
  event.preventDefault()
  if ((keyword.value.match(/@/g)?.length ?? 0) > 1 && parseEmails(keyword.value).error) {
    queryTools.value?.openEmails(keyword.value)
  }
}

function clearEmailSearch() {
  if (searchEmails(keyword.value)) keyword.value = ''
  directoryFilters.value = { ...directoryFilters.value, emails: undefined }
}

function selectSort(field: string | string[]) {
  if (field === '') sort.value = null
  else if (isSortField(field) && sort.value?.sort_by !== field) sort.value = initialSort(field)
}

function clearApiMissing() {
  if (apiMissing.value) void router.replace({ query: { ...route.query, api_missing: undefined } })
}

function resetDirectoryFilters() {
  directoryFilters.value = {}
  claimFilter.value = 'all'
  keyword.value = ''
  groupFilter.value = 'all'
  statusFilter.value = 'all'
}

// An overview link represents all matching accounts, even when this page was cached.
watch(apiMissing, field => { if (field) resetDirectoryFilters() })

function clearFilters() {
  resetDirectoryFilters()
  clearApiMissing()
}

const manageMenu = computed(() => [
  { key: 'groups', label: '账号组管理', disabled: accountGroupsLoading.value },
  { key: 'refresh_all', label: '刷新全部账号信息', disabled: !accountAllTotal.value || batchBusy.value },
])
function manage(key: string) {
  if (key === 'groups') openAccountGroupsModal()
  if (key === 'refresh_all') void refreshAllAccounts()
}

const refreshProgressItems = computed(() => buildAccountProgressMetricItems(
  refreshProgressMetricLabel.value,
  refreshProgressMetricValue.value,
  refreshProgressStatusText.value,
))

const {
  accountEntryItems,
  batchMenuItems,
  handleBatchAction,
  handleAccountEntryAction,
} = useAccountActionMenuRuntime({
  selectedCount,
  accountAllTotal,
  accountGroupsLoading,
  bindAccountGroupOptions,
  selectedBindGroupId,
  openCreateModal,
  openImportModal,
  openBatchLogin: openBatchLoginDrawer,
  openExport,
  setClaimed: claimed => setBatchClaimed(selectedRows.value, claimed),
  runBulkAction,
  bindSelectedAccountsToGroup,
})

const rechargeSections = computed(() => [
  { key: 'subscription', label: '最近订阅支付', record: rechargeResult.value?.latest_subscription || null },
  { key: 'credit', label: '最近额度充值', record: rechargeResult.value?.latest_credit || null },
])
const rechargeTimeFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})

function formatRechargeTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '时间未知' : rechargeTimeFormatter.format(date).replace(/\//g, '-')
}

async function queryRechargeInfo(item: Account) {
  if (rechargeBusyId.value || item.is_demo) return
  rechargeBusyId.value = item.id
  try {
    rechargeResult.value = await accountsApi.queryRechargeInfo(item.id)
    rechargeAccount.value = item.email || item.id
    await loadData({ silentErrorToast: true })
  }
  catch (error) {
    toast.error(errorMessage(error, '请检查登录状态和代理后重试'), '充值时间查询失败', 7000)
  }
  finally {
    rechargeBusyId.value = ''
  }
}

function closeRechargeModal() {
  rechargeResult.value = null
  rechargeAccount.value = ''
}

async function copyAccountField(value: string, label: string) {
  const text = String(value || '').trim()
  if (!text || text === '-') return
  try {
    await navigator.clipboard.writeText(text)
    toast.success(`${label}已复制`)
  }
  catch (error) {
    toast.error(errorMessage(error, '复制失败'), `复制${label}失败`)
  }
}

function openHeadlessLogin(item: Account, enableAuto = false) {
  headlessLoginAccount.value = item
  headlessEnableAuto.value = enableAuto
  headlessLoginForm.value = {
    password: '',
    totp_secret: '',
    otp_url: '',
    proxy: item.proxy?.includes('://') ? item.proxy : '',
  }
}

function clearHeadlessLogin() {
  headlessLoginAccount.value = null
  headlessEnableAuto.value = false
  headlessLoginForm.value = { password: '', totp_secret: '', otp_url: '', proxy: '' }
}

function closeHeadlessLogin() {
  if (!apiKeyBusyId.value) clearHeadlessLogin()
}

async function performOpenAIAPIKeyExtraction(item: Account, credentials?: OpenAIHeadlessLoginCredentials) {
  const result = await accountsApi.extractOpenAIAPIKey(item.id, credentials)
  if (result.apiKey) {
    createdAPIKey.value = result.apiKey
    createdAPIKeyAccount.value = item.email || item.id
    createdAPIKeyWarning.value = result.warning
  }
  if (result.warning) {
    toast.warning(result.warning, result.created ? 'Key 已创建，但部分数据未刷新' : 'API Key')
  }
  else {
    toast.success(result.created ? 'API Key 创建成功，完整密钥仅本次显示' : 'API Key 余量已刷新')
  }
  await loadData({ silentErrorToast: true })
}

async function extractOpenAIAPIKey(item: Account) {
  if (apiKeyBusyId.value) return
  if (!item.openai_api_key?.has_platform_credentials) {
    openHeadlessLogin(item)
    return
  }
  apiKeyBusyId.value = item.id
  try {
    await performOpenAIAPIKeyExtraction(item)
  }
  catch (error) {
    toast.error(errorMessage(error, '请重新协议登录后再试'), 'API Key 操作失败', 7000)
    await loadData({ silentErrorToast: true })
  }
  finally {
    apiKeyBusyId.value = ''
  }
}

async function startHeadlessLogin() {
  const item = headlessLoginAccount.value
  if (!item || apiKeyBusyId.value) return
  const enableAuto = headlessEnableAuto.value
  const credentials = { ...headlessLoginForm.value }
  if (!credentials.password.trim() && !credentials.otp_url.trim()) {
    toast.warning('请输入账号密码或收码 API')
    return
  }
  apiKeyBusyId.value = item.id
  try {
    if (enableAuto) {
      await accountsApi.setOpenAIAPIKeyAuto(item.id, true, credentials)
      toast.success('已开启自动提取，订阅付款满 7 天后会再次核验有效期')
      await loadData({ silentErrorToast: true })
    }
    else {
      await performOpenAIAPIKeyExtraction(item, credentials)
    }
    clearHeadlessLogin()
  }
  catch (error) {
    toast.error(
      errorMessage(error, '请检查登录信息、二次验证和网络代理后重试'),
      enableAuto ? '登录或开启自动提取失败' : '无头登录或 Key 提取失败',
      8000,
    )
    await loadData({ silentErrorToast: true })
  }
  finally {
    apiKeyBusyId.value = ''
  }
}

async function toggleOpenAIAPIKeyAuto(item: Account) {
  if (apiKeyAutoBusyId.value || apiKeyBusyId.value) return
  const enabled = !item.openai_api_key?.auto_extract
  if (enabled && !item.openai_api_key?.has_platform_credentials) {
    openHeadlessLogin(item, true)
    return
  }
  apiKeyAutoBusyId.value = item.id
  try {
    await accountsApi.setOpenAIAPIKeyAuto(item.id, enabled)
    toast.success(enabled ? '已开启自动提取，订阅付款满 7 天且仍有效时执行' : '已关闭自动提取')
    await loadData({ silentErrorToast: true })
  }
  catch (error) {
    toast.error(errorMessage(error, '自动提取设置失败'), '设置失败')
  }
  finally {
    apiKeyAutoBusyId.value = ''
  }
}

function closeCreatedAPIKeyModal() {
  createdAPIKey.value = ''
  createdAPIKeyAccount.value = ''
  createdAPIKeyWarning.value = ''
}

async function copyCreatedAPIKey() {
  if (!createdAPIKey.value) return
  try {
    await navigator.clipboard.writeText(createdAPIKey.value)
    toast.success('完整 API Key 已复制')
  }
  catch (error) {
    toast.error(errorMessage(error, '复制失败'), '复制 API Key 失败')
  }
}

function openManualTokenFile() {
  if (!manualTokenFileInputRef.value || importBusy.value) return
  manualTokenFileInputRef.value.value = ''
  manualTokenFileInputRef.value.click()
}

async function handleManualTokenFileChange(event: Event) {
  const target = event.target as HTMLInputElement | null
  const file = target?.files?.[0]
  await importTokenTextFile(file)
  if (target) target.value = ''
}
</script>
