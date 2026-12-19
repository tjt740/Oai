<template>
  <ModalShell open max-width="30rem" @close="close">
    <form @submit.prevent="download" @keydown.esc.prevent="close">
      <ModalHeader title="批量导出账号资料" :close-disabled="busy" @close="close" />
      <ModalBody class="space-y-5 text-sm">
        <fieldset class="space-y-2.5" :disabled="busy">
          <legend class="ui-field-label">导出范围</legend>
          <label v-if="selected.length" class="flex cursor-pointer items-center gap-2 accent-primary">
            <input v-model="scope" type="radio" name="scope" value="selected" />已选账号（{{ selected.length }}）
          </label>
          <label class="flex cursor-pointer items-center gap-2 accent-primary">
            <input v-model="scope" type="radio" name="scope" value="filtered" />全部筛选结果（{{ total }}，含所有分页）
          </label>
        </fieldset>
        <fieldset class="space-y-3" :disabled="busy">
          <legend class="ui-field-label">导出内容</legend>
          <label class="flex cursor-pointer items-center gap-2 accent-primary">
            <input v-model="mode" type="radio" name="content" value="original" />原始导入资料
          </label>
          <div v-if="mode === 'original'" class="space-y-2 rounded-lg bg-muted p-3 text-xs leading-relaxed">
            <p v-if="draft && !file">将按邮箱匹配当前浏览器「协议登录」输入框中的资料，也可选择其他原文件。</p>
            <p v-else>请选择导入时使用的 TXT 或 JSON 数组文件，按邮箱匹配原始记录。</p>
            <input type="file" class="block w-full" accept=".txt,.json,text/plain,application/json"
              aria-label="选择原始导入文件" @change="chooseFile" />
            <p class="text-muted-foreground">原文件只在本机处理。下载内容保留原字段，请妥善保管。</p>
          </div>
          <label class="flex cursor-pointer items-center gap-2 accent-primary">
            <input v-model="mode" type="radio" name="content" value="profile" />已保存账号资料（TXT）
          </label>
          <p class="pl-5 text-xs text-muted-foreground">邮箱----账号 ID----用户 ID----套餐</p>
        </fieldset>
        <p v-if="error" role="alert" class="text-xs text-destructive">{{ error }}</p>
        <p v-if="partial" role="status" class="text-xs leading-relaxed">
          匹配到 {{ partial.count }} 条，另有 {{ partial.skipped }} 条邮箱缺失、重复或未匹配。继续将只导出匹配项。
        </p>
      </ModalBody>
      <ModalFooter>
        <Button type="button" size="sm" variant="outline" :disabled="busy" @click="close">取消</Button>
        <Button type="submit" size="sm" variant="primary" :disabled="busy || (mode === 'original' && !file && !draft)">
          {{ busy ? '准备中…' : partial ? '导出匹配项' : '下载文件' }}
        </Button>
      </ModalFooter>
    </form>
  </ModalShell>
</template>

<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { Button } from 'nanocat-ui'
import ModalShell from '@/components/ai/ModalShell.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import { accountsApi, type AccountListParams } from '@/api/accounts'
import { useBatchLoginStore } from '@/stores/batchLogin'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { profileLine } from './profileView'
import { originalRows, downloadText } from './profileExport'

const props = defineProps<{ filters: AccountListParams; selected: string[]; total: number }>()
const emit = defineEmits<{ close: [] }>()
const toast = useToast()
const store = useBatchLoginStore()
const draft = computed(() => store.draft.input.trim() ? store.draft.input : '')
const scope = ref(props.selected.length ? 'selected' : 'filtered')
const mode = ref(draft.value ? 'original' : 'profile')
const file = shallowRef<File>()
const busy = ref(false)
const error = ref('')
const partial = shallowRef<ReturnType<typeof originalRows>>()

watch([scope, mode, file, draft], () => {
  error.value = ''
  partial.value = undefined
  if (mode.value !== 'original') file.value = undefined
})

function chooseFile(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0]
}

function close() {
  if (!busy.value) emit('close')
}

async function download() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    let result = partial.value
    if (!result) {
      const selection = scope.value === 'selected' ? props.selected : null
      if (selection?.some(id => !id)) throw new Error('账号资料已变更，请刷新列表后重试')
      const { items } = await accountsApi.exportProfiles(props.filters, selection)
      if (!items.length) throw new Error('当前范围没有可导出的账号')
      if (mode.value === 'original') {
        const source = file.value ? await file.value.text() : draft.value
        result = originalRows(source, items.map(row => row.email))
        if (!result.count) throw new Error('没有匹配到唯一的原始记录，请检查邮箱和原文件是否对应、是否有重复行。')
        if (result.skipped) {
          partial.value = result
          return
        }
      } else {
        result = { text: items.map(row => profileLine(row, 'profile')).join('\n'), format: 'txt', count: items.length, skipped: 0 }
      }
    }
    downloadText(result.text, result.format, result.count)
    toast.success(`已导出 ${result.count} 条账号资料`, undefined, 1800)
    emit('close')
  } catch (e) {
    error.value = errorMessage(e, '导出失败，请刷新列表后重试')
  } finally {
    busy.value = false
  }
}
</script>
