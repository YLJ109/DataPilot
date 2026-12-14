<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRouter, useRoute } from 'vue-router'
import { NAlert, NButton, NInput, NSpin } from 'naive-ui'

import { postLoginDestination } from './returnTarget'
import { ApiError } from '@/shared/errors'
import { loginUser } from './api'
import { useSessionStore } from './session'
import AccountLayout from './AccountLayout.vue'
import PasswordInput from './PasswordInput.vue'

const session = useSessionStore()
const router = useRouter()
const route = useRoute()
let enteringWorkspace = false
watch(
  () => session.user,
  (user) => {
    if (user && session.phase === 'ready' && !enteringWorkspace) {
      enteringWorkspace = true
      void router.replace(postLoginDestination(route.query.returnTo)).finally(() => {
        enteringWorkspace = false
      })
    }
  },
  { immediate: true },
)

const email = ref('')
const password = ref('')
const submitting = ref(false)
const errorMessage = ref('')
let active = true

onMounted(() => {
  void session.restore()
})

onBeforeUnmount(() => {
  active = false
  password.value = ''
})

async function submit() {
  if (submitting.value || session.phase !== 'ready' || session.user) return

  submitting.value = true
  errorMessage.value = ''

  const input = {
    email: email.value.trim(),
    password: password.value,
  }
  password.value = ''

  try {
    await loginUser(input)
    if (!active) return

    // 确认 Cookie 确实能建立登录状态
    await session.restore()

    if (active && session.phase === 'ready' && !session.user) {
      errorMessage.value = '未能保持登录，请检查浏览器是否允许 Cookie'
    }
  } catch (error) {
    if (active) {
      errorMessage.value = error instanceof ApiError ? error.message : '未能确认登录结果'
    }
  } finally {
    input.password = ''
    if (active) submitting.value = false
  }
}
</script>

<template>
  <AccountLayout>
    <template v-if="session.phase === 'unknown' || session.phase === 'loading'">
      <div class="auth-state">
        <NSpin size="small" />
        <p role="status">正在确认登录状态…</p>
      </div>
    </template>

    <template v-else-if="session.phase === 'error'">
      <h1>暂时无法访问账户</h1>
      <NAlert type="error" :bordered="false">{{ session.message }}</NAlert>
      <NButton attr-type="button" block size="large" @click="session.restore()">重试</NButton>
    </template>

    <p v-else-if="session.user" role="status">正在进入工作区…</p>

    <form v-else :aria-busy="submitting" @submit.prevent="submit">
      <h1>登录</h1>

      <fieldset :disabled="submitting">
        <label for="login-email">邮箱</label>
        <NInput
          v-model:value="email"
          size="large"
          placeholder="you@example.com"
          :input-props="{
            id: 'login-email',
            name: 'email',
            type: 'email',
            autocomplete: 'email',
            maxlength: 320,
            required: true,
          }"
        />

        <label for="login-password">密码</label>
        <PasswordInput id="login-password" v-model="password" autocomplete="current-password" />

        <NButton attr-type="submit" type="primary" size="large" block :loading="submitting">
          {{ submitting ? '登录中…' : '登录' }}
        </NButton>
      </fieldset>

      <NAlert v-if="errorMessage" type="error" :bordered="false">{{ errorMessage }}</NAlert>

      <p class="account-switch">还没有账户？<RouterLink to="/register">创建账户</RouterLink></p>
    </form>
  </AccountLayout>
</template>
