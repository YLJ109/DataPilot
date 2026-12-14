import { beforeEach, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { useSessionStore } from '@/modules/identity/session'
import { useAnalysisContextStore } from './contextStore'

beforeEach(() => setActivePinia(createPinia()))
it('同账户跨页面沿用数据，退出或切换账户清除选择', async () => {
  const session = useSessionStore()
  session.user = { id: 'one', email: 'one@example.test', created_at: '' }
  const store = useAnalysisContextStore()
  store.context = {
    dataset_id: 'data',
    dataset_version_id: 'version',
    related_inputs: [],
    knowledge_version_ids: [],
    label: '订单',
  }
  expect(useAnalysisContextStore().context?.dataset_id).toBe('data')
  session.user = { id: 'two', email: 'two@example.test', created_at: '' }
  await nextTick()
  expect(store.context).toBeNull()
  store.context = {
    dataset_id: 'other',
    related_inputs: [],
    knowledge_version_ids: [],
    label: '其他',
  }
  session.expire()
  await nextTick()
  expect(store.context).toBeNull()
})
