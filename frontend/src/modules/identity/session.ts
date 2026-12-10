import { ref } from 'vue'
import { defineStore } from 'pinia'

import { ApiError } from '@/shared/errors'
import { fetchCurrentUser, logoutUser, type UserOutput } from './api'

export const useSessionStore = defineStore('identity-session', () => {
  const user = ref<UserOutput | null>(null)
  const phase = ref<'unknown' | 'loading' | 'ready' | 'error'>('unknown')
  const message = ref('')
  const loggingOut = ref(false)

  let revision = 0

  async function restore() {
    if (loggingOut.value) return

    const current = ++revision
    phase.value = 'loading'
    message.value = ''

    try {
      const result = await fetchCurrentUser()

      if (current !== revision) return

      user.value = result
      phase.value = 'ready'
    } catch (error) {
      if (current !== revision) return

      user.value = null

      if (error instanceof ApiError && error.status === 401) {
        phase.value = 'ready'
      } else {
        phase.value = 'error'
        message.value = error instanceof ApiError ? error.message : '无法确认登录状态'
      }
    }
  }

  async function signOut() {
    if (loggingOut.value) return

    // 较早发出的查询不能恢复已退出的身份
    ++revision
    loggingOut.value = true
    message.value = ''

    try {
      await logoutUser()
      user.value = null
      phase.value = 'ready'
    } catch (error) {
      user.value = null
      phase.value = 'error'
      message.value = error instanceof ApiError ? error.message : '未能确认退出结果'
    } finally {
      loggingOut.value = false
    }
  }

  function expire() {
    ++revision
    user.value = null
    phase.value = 'ready'
    message.value = ''
  }

  return {
    user,
    phase,
    message,
    loggingOut,
    restore,
    signOut,
    expire,
  }
})
