<template>
  <PagePanel class="mx-auto max-w-xl text-center">
    <h1 class="text-xl font-semibold text-foreground">当前密钥没有管理权限</h1>
    <p class="mt-3 text-sm leading-6 text-muted-foreground">
      此控制台仅用于 OpenAI 账号和 API Key 管理。请退出后使用最高管理员账号登录。
    </p>
  </PagePanel>
</template>

<script setup lang="ts">
import PagePanel from '@/components/ai/PagePanel.vue'
</script>
