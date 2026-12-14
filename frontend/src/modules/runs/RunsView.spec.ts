import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import RunsView from './RunsView.vue'
import { getTask, listTasks } from '@/modules/analysis/api'

vi.mock('@/modules/analysis/api', async (load) => ({
  ...(await load<typeof import('@/modules/analysis/api')>()),
  listTasks: vi.fn<typeof listTasks>(),
  getTask: vi.fn<typeof getTask>(),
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

it.each([
  ['workflow', '/workflows?workflow=22222222-2222-4222-8222-222222222222', '返回工作流历史'],
  ['evaluation', '/evaluations/22222222-2222-4222-8222-222222222222', '返回评测结果'],
  ['report', '/reports/22222222-2222-4222-8222-222222222222', '返回报告'],
  ['analysis', '/analysis/22222222-2222-4222-8222-222222222222', '返回对话'],
  ['https://evil.invalid', '/analysis/11111111-1111-4111-8111-111111111111', '返回对话'],
])('运行详情只接受白名单来源%s', async (source, target, label) => {
  const { getTask } = await import('@/modules/analysis/api')
  vi.mocked(getTask).mockResolvedValue({
    id: '11111111-1111-4111-8111-111111111111',
    question: '分析',
  } as Awaited<ReturnType<typeof getTask>>)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/runs/:id?', component: RunsView }],
  })
  await router.push({
    path: '/runs/11111111-1111-4111-8111-111111111111',
    query: { source, sourceId: '22222222-2222-4222-8222-222222222222' },
  })
  wrapper = mount(RunsView, {
    global: { plugins: [router, createPinia()], stubs: { TaskRunDetails: true } },
  })
  await flushPromises()
  expect(
    wrapper
      .findAll('a')
      .find((item) => item.text() === label)
      ?.attributes('href'),
  ).toBe(target)
})
