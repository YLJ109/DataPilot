<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { NAlert, NButton, NInput } from 'naive-ui'

import { ApiError } from '@/shared/errors'
import { registerUser } from './api'
import AccountLayout from './AccountLayout.vue'
import PasswordInput from './PasswordInput.vue'

const email = ref('')
const password = ref('')
const submitting = ref(false)
const errorMessage = ref('')
const successMessage = ref('')
let active = true

onBeforeUnmount(() => {
  active = false
  password.value = ''
})

async function submit() {
  if (submitting.value) return
  errorMessage.value = ''
  successMessage.value = ''
  const length = Array.from(password.value).length
  if (length < 8 || length > 20 || !/[\p{L}\p{P}\p{S}]/u.test(password.value)) {
    errorMessage.value = '密码须为 8–20 个字符，至少包含一个字母或符号'
    return
  }
  submitting.value = true

  // 不在组件中长期保留密码，也不记录请求对象或 Axios 错误配置。
  const input = { email: email.value.trim(), password: password.value }
  password.value = ''
  try {
    const user = await registerUser(input)
    if (active) successMessage.value = `账户 ${user.email} 已创建。`
  } catch (error) {
    if (active) {
      errorMessage.value =
        error instanceof ApiError ? error.message : '未能确认注册结果，请稍后核对'
    }
  } finally {
    input.password = ''
    if (active) submitting.value = false
  }
}
</script>

<template>
  <AccountLayout>
    <form :aria-busy="submitting" @submit.prevent="submit">
      <h1>创建账户</h1>
      <fieldset :disabled="submitting">
        <label for="email">邮箱</label>
        <NInput
          v-model:value="email"
          size="large"
          placeholder="you@example.com"
          :input-props="{
            id: 'email',
            name: 'email',
            type: 'email',
            autocomplete: 'email',
            maxlength: 320,
            required: true,
          }"
        />
        <label for="password">密码</label>
        <PasswordInput
          id="password"
          v-model="password"
          autocomplete="new-password"
          describedby="password-hint"
        />
        <small id="password-hint">8–20 个字符，至少包含一个字母或符号</small>
        <NButton attr-type="submit" type="primary" size="large" block :loading="submitting">
          {{ submitting ? '提交中…' : '创建账户' }}
        </NButton>
      </fieldset>
      <NAlert v-if="errorMessage" type="error" :bordered="false">{{ errorMessage }}</NAlert>
      <p v-if="successMessage" role="status" class="auth-success">{{ successMessage }}</p>
      <p class="account-switch">
        <RouterLink to="/login">{{
          successMessage ? '账户已就绪，前往登录 →' : '已有账户？登录'
        }}</RouterLink>
      </p>
    </form>
  </AccountLayout>
</template>
