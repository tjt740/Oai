<template>
  <button class="ac-icon" aria-label="设置列表列" title="设置显示列和顺序" @click="open">
    <AccountIcon name="columns" :size="18" />
  </button>
  <dialog ref="dialog" class="ac-picker ac-surface" aria-label="列表设置" @click.self="dialog?.close()">
    <div class="ac-detail-nav">
      <strong>列表设置</strong>
      <button class="ac-icon" aria-label="关闭列表设置" @click="dialog?.close()"><AccountIcon name="close" /></button>
    </div>
    <div class="ac-picker-body">
      <p>勾选要显示的列，上下调整顺序。账号固定在首列。</p>
      <div v-for="(key, index) in draftOrder" :key="key" class="ac-picker-item">
        <label>
          <input v-model="draftVisible" class="ac-check" type="checkbox" :value="key" :disabled="key === 'email'" />
          {{ ACCOUNT_COLUMN_MAP[key].label }}
        </label>
        <template v-if="index">
          <button v-for="offset in [-1, 1]" :key="offset" class="ac-icon"
            :aria-label="(offset < 0 ? '上移' : '下移') + ACCOUNT_COLUMN_MAP[key].label"
            :disabled="index + offset < 1 || index + offset >= draftOrder.length"
            @click="move(index, offset)">
            <AccountIcon :name="offset === -1 ? 'up' : 'down'" />
          </button>
        </template>
      </div>
    </div>
    <div class="ac-picker-footer">
      <button @click="reset">恢复默认</button>
      <button class="ac-primary" @click="save">应用</button>
    </div>
  </dialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import AccountIcon from './AccountIcon.vue'
import {
  ACCOUNT_COLUMN_MAP, DEFAULT_ACCOUNT_COLUMN_ORDER, DEFAULT_VISIBLE_COLUMNS, type AccountColumnKey,
} from './accountColumns'

const props = defineProps<{ order: AccountColumnKey[]; visible: AccountColumnKey[] }>()
const emit = defineEmits<{ save: [order: AccountColumnKey[], visible: AccountColumnKey[]] }>()
const dialog = ref<HTMLDialogElement>()
const draftOrder = ref<AccountColumnKey[]>([])
const draftVisible = ref<AccountColumnKey[]>([])

function open() {
  draftOrder.value = [...props.order]
  draftVisible.value = [...props.visible]
  dialog.value?.showModal()
}

function move(index: number, offset: number) {
  const order = draftOrder.value
  const [key] = order.splice(index, 1)
  order.splice(index + offset, 0, key)
}

function reset() {
  draftOrder.value = [...DEFAULT_ACCOUNT_COLUMN_ORDER]
  draftVisible.value = [...DEFAULT_VISIBLE_COLUMNS]
}

function save() {
  emit('save', draftOrder.value, draftVisible.value)
  dialog.value?.close()
}
</script>
