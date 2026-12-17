<template>
  <div class="min-h-screen px-4">
    <div class="flex min-h-screen items-center justify-center">
      <div class="w-full max-w-md rounded-[2.5rem] border border-border bg-card p-10 shadow-2xl shadow-black/10">
        <div class="text-center">
          <h1 class="text-3xl font-semibold text-foreground">Oai</h1>
          <p class="mt-2 text-sm text-muted-foreground">控制台登录</p>
        </div>

        <form class="mt-8 space-y-6" @submit.prevent="handleLogin">
          <div class="space-y-2">
            <label for="username" class="ui-field-label text-sm font-medium text-foreground">管理员账号</label>
            <Input
              id="username"
              v-model="username"
              autocomplete="username"
              size="md"
              block
              placeholder="输入管理员账号"
              :disabled="isLoading"
            />
          </div>

          <div class="space-y-2">
            <label for="password" class="ui-field-label text-sm font-medium text-foreground">管理员密码</label>
            <Input
              id="password"
              v-model="password"
              type="password"
              autocomplete="current-password"
              size="md"
              block
              placeholder="输入管理员密码"
              :disabled="isLoading"
            />
          </div>

          <Button
            type="submit"
            size="md"
            variant="primary"
            block
            :disabled="isLoading || !username || !password"
          >
            {{ isLoading ? '登录中...' : '登录' }}
          </Button>
        </form>

      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { Button, Input } from 'nanocat-ui'
import { useToast } from '@/composables/useToast'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const authStore = useAuthStore()
const toast = useToast()

const username = ref('')
const password = ref('')
const isLoading = ref(false)

async function handleLogin() {
  if (!username.value || !password.value) return

  isLoading.value = true

  try {
    const loggedIn = await authStore.login(username.value, password.value)
    if (!loggedIn) {
      toast.error('账号或密码错误。')
      return
    }
    await router.push(authStore.isUser ? { name: 'access-denied' } : { name: 'overview' })
  } catch (error: any) {
    toast.error(error.message || '登录失败，请检查账号和密码。')
  } finally {
    isLoading.value = false
  }
}
</script>
