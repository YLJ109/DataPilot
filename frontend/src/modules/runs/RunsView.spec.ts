import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import RunsView from './RunsView.vue'
import { listTasks } from '@/modules/analysis/api'

vi.mock('@/modules/analysis/api', async (load) => ({
  ...(await load<typeof import('@/modules/analysis/api')>()),
  listTasks: vi.fn<typeof listTasks>(),
}))
let wrapper: VueWrapper
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
async function page() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/runs', component: RunsView }],
  })
  await router.push('/runs')
  wrapper = mount(RunsView, { global: { plugins: [router, createPinia()] } })
  await flushPromises()
}
it('加载失败显示错误，不伪装成没有记录', async () => {
  vi.mocked(listTasks).mockRejectedValue(new Error('服务暂时不可用'))
  await page()
  expect(wrapper.get('[role="alert"]').text()).toContain('服务暂时不可用')
  expect(wrapper.find('.empty-state').exists()).toBe(false)
})
it('确实没有记录时说明产生记录的条件', async () => {
  vi.mocked(listTasks).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  await page()
  expect(wrapper.get('.empty-state').text()).toContain('尚未发起分析')
})
