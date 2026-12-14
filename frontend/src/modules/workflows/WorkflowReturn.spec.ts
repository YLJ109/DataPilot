import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import WorkflowsView from './WorkflowsView.vue'
import { getWorkflow, listWorkflowRuns, listWorkflows, type Workflow } from './api'

vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  getWorkflow: vi.fn<typeof getWorkflow>(),
  listWorkflows: vi.fn<typeof listWorkflows>(),
  listWorkflowRuns: vi.fn<typeof listWorkflowRuns>(),
}))
let wrapper: VueWrapper
const identifier = '22222222-2222-4222-8222-222222222222'
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
async function page(value: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/workflows', component: WorkflowsView }],
  })
  await router.push({ path: '/workflows', query: { workflow: value } })
  wrapper = mount(WorkflowsView, {
    global: { plugins: [router], stubs: { WorkspaceLayout: { template: '<div><slot /></div>' } } },
  })
  await flushPromises()
}
it('来源不在当前列表时仍按授权单项接口恢复历史', async () => {
  vi.mocked(listWorkflows).mockResolvedValue([])
  vi.mocked(getWorkflow).mockResolvedValue({
    id: identifier,
    name: '归档来源',
    template: {},
  } as Workflow)
  vi.mocked(listWorkflowRuns).mockResolvedValue([])
  await page(identifier)
  expect(getWorkflow).toHaveBeenCalledExactlyOnceWith(identifier)
  expect(listWorkflowRuns).toHaveBeenCalledExactlyOnceWith(identifier, 1)
})
it('任意URL或非法工作流标识不能触发来源读取', async () => {
  vi.mocked(listWorkflows).mockResolvedValue([])
  await page('https://evil.invalid')
  expect(getWorkflow).not.toHaveBeenCalled()
  expect(listWorkflowRuns).not.toHaveBeenCalled()
})
