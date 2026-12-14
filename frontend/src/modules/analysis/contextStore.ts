import { ref, watch } from 'vue'
import { defineStore } from 'pinia'
import { useSessionStore } from '@/modules/identity/session'
import type { AnalysisContext } from './AnalysisContextDialog.vue'

export const useAnalysisContextStore = defineStore('analysis-context', () => {
  const context = ref<AnalysisContext | null>(null)
  const session = useSessionStore()
  watch(
    () => session.user?.id,
    () => {
      context.value = null
    },
  )
  return { context }
})
