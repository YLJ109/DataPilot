import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import type { Pinia } from 'pinia'
import { useAnalysisContextStore } from './contextStore'
import { NButton } from 'naive-ui'
import { getAgentServiceStatus, getTask, listTasks, approveTask, type Task } from './api'
import { getVersion } from '@/modules/datasets/api'
import AnalysisView from './AnalysisView.vue'
import PlanEditor from './PlanEditor.vue'
import TaskRunDetails from '@/modules/runs/TaskRunDetails.vue'
import AppModal from '@/shared/ui/AppModal.vue'
import PlanSummary from './PlanSummary.vue'

vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  getTask: vi.fn<typeof getTask>(),
  listTasks: vi.fn<typeof listTasks>(),
  approveTask: vi.fn<typeof approveTask>(),
  getAgentServiceStatus: vi.fn<typeof getAgentServiceStatus>(),
}))
vi.mock('@/modules/datasets/api', async (load) => ({
  ...(await load<typeof import('@/modules/datasets/api')>()),
  getVersion: vi.fn<typeof getVersion>(),
}))
const task = {
  id: 'task-1',
  question: '比较销售额',
  status: 'awaiting_approval',
  phase: 'approval',
  plan_revision: 1,
  dataset_id: 'data-1',
  dataset_version_id: 'version-1',
  related_inputs: [],
  created_at: '2026-12-10T10:00:00Z',
  knowledge_version_ids: [],
  approved_revision: null,
  result: null,
  error_code: null,
  plan: {
    metric: '销售额',
    definition: '实收销售额',
    currency: 'CNY',
    date_column: '日期',
    amount_column: '金额',
    dimension_column: null,
    baseline: { start: '2026-04-01', end: '2026-06-30' },
    comparison: { start: '2026-07-01', end: '2026-09-30' },
    filters: {},
    evidence_ids: [],
    limitations: [],
  },
} as Task
let wrapper: VueWrapper
let pinia: Pinia
beforeEach(() => {
  vi.mocked(getAgentServiceStatus).mockResolvedValue({ available: true, reason: null })
  vi.mocked(getTask).mockResolvedValue(task)
  vi.mocked(listTasks).mockResolvedValue({ items: [task], total: 1, page: 1, page_size: 20 })
  vi.mocked(getVersion).mockResolvedValue({ profile: { columns: ['日期', '金额'] } } as Awaited<
    ReturnType<typeof getVersion>
  >)
  vi.stubGlobal(
    'EventSource',
    class {
      close() {}
      addEventListener() {}
    },
  )
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})
async function page() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/analysis/:id?', component: AnalysisView }],
  })
  await router.push('/analysis/task-1')
  pinia = createPinia()
  wrapper = mount(AnalysisView, { global: { plugins: [router, pinia] } })
  await flushPromises()
  return wrapper
}
it('正文保留聊天，完整计划和执行详情按需打开', async () => {
  await page()
  expect(
    wrapper
      .findAllComponents(AppModal)
      .find((item) => item.props('title') === '分析计划')!
      .props('show'),
  ).toBe(false)
  expect(wrapper.findComponent(TaskRunDetails).exists()).toBe(false)
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '分析计划')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.findComponent(PlanSummary).exists()).toBe(true)
  expect(wrapper.findComponent(PlanEditor).exists()).toBe(false)
  expect(approveTask).not.toHaveBeenCalled()
})
it('真实服务状态离线时解释排队原因，仍可取消', async () => {
  vi.mocked(getAgentServiceStatus).mockResolvedValue({ available: false, reason: 'worker_offline' })
  vi.mocked(getTask).mockResolvedValue({ ...task, status: 'pending' })
  await page()
  expect(wrapper.text()).toContain('智能体服务暂不可用，已提交的请求会保留，恢复后继续处理。')
  expect(
    wrapper
      .findAllComponents(NButton)
      .find((item) => item.text() === '取消')!
      .props('disabled'),
  ).not.toBe(true)
})
it('服务在线不显示停机警告', async () => {
  await page()
  expect(wrapper.text()).not.toContain('智能体服务暂不可用')
  expect(wrapper.text()).not.toContain('暂时无法确认智能体服务状态')
  expect(wrapper.text()).not.toContain('正在确认智能体服务状态')
})
it('切换同主表对话仍恢复完整知识、关联和预算；SQL未冻结恢复连接', async () => {
  await page()
  const next = {
    ...task,
    id: 'task-2',
    knowledge_version_ids: ['rules-2'],
    related_inputs: [{ dataset_id: 'refund', version_id: 'refund-v2' }],
    budget_cents: 250,
  }
  vi.mocked(getTask).mockResolvedValue(next)
  await wrapper.vm.$router.push('/analysis/task-2')
  await flushPromises()
  expect(useAnalysisContextStore(pinia).context).toMatchObject({
    knowledge_version_ids: ['rules-2'],
    related_inputs: next.related_inputs,
    budget_cents: 250,
  })
  vi.mocked(getTask).mockResolvedValue({
    ...task,
    id: 'task-3',
    source_id: 'source',
    dataset_version_id: null,
  })
  await wrapper.vm.$router.push('/analysis/task-3')
  await flushPromises()
  expect(useAnalysisContextStore(pinia).context).toMatchObject({
    source_id: 'source',
    dataset_id: task.dataset_id,
  })
  expect(useAnalysisContextStore(pinia).context?.dataset_version_id).toBeUndefined()
})
it('普通分析直接显示业务摘要，一次确认沿用原计划版本执行', async () => {
  vi.mocked(approveTask).mockResolvedValue({ ...task, status: 'pending' })
  await page()
  expect(wrapper.text()).toContain('对比2026-04-01')
  expect(wrapper.findComponent(PlanEditor).exists()).toBe(false)
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '开始分析')!
    .trigger('click')
  await flushPromises()
  expect(approveTask).toHaveBeenCalledWith(task.id, task.plan_revision)
})
it('查询失败显示状态未知而非离线，重试成功后恢复', async () => {
  vi.mocked(getAgentServiceStatus).mockRejectedValueOnce(new Error('服务查询失败'))
  await page()
  expect(wrapper.text()).toContain('暂时无法确认智能体服务状态')
  expect(wrapper.text()).not.toContain('智能体服务暂不可用')
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '重试')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.text()).not.toContain('暂时无法确认智能体服务状态')
})
it('完成后的计划显示业务摘要，不显示一屏禁用表单', async () => {
  vi.mocked(getTask).mockResolvedValue({ ...task, status: 'succeeded' })
  await page()
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '分析计划')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.findComponent(PlanEditor).exists()).toBe(false)
  expect(wrapper.findComponent(PlanSummary).exists()).toBe(true)
})
it('未保存计划不能确认执行，放弃后回到对话', async () => {
  await page()
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '查看分析内容')!
    .trigger('click')
  await flushPromises()
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '调整分析内容')!
    .trigger('click')
  await flushPromises()
  wrapper.getComponent(PlanEditor).vm.$emit('dirty', true)
  await flushPromises()
  expect(
    wrapper
      .findAllComponents(NButton)
      .find((item) => item.text() === '开始分析')!
      .props('disabled'),
  ).toBe(true)
  expect(approveTask).not.toHaveBeenCalled()
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '放弃修改')!
    .trigger('click')
  await flushPromises()
  expect(
    wrapper
      .findAllComponents(AppModal)
      .find((item) => item.props('title') === '分析计划')!
      .props('show'),
  ).toBe(false)
})
