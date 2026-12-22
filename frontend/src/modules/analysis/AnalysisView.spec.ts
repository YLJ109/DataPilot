import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import type { Pinia } from 'pinia'
import { useAnalysisContextStore } from './contextStore'
import { NButton } from 'naive-ui'
import {
  deleteConversation,
  getAgentServiceStatus,
  getTask,
  listTasks,
  approveTask,
  loadExampleData,
  createTask,
  type Task,
} from './api'
import { getVersion } from '@/modules/datasets/api'
import AnalysisView from './AnalysisView.vue'
import PlanEditor from './PlanEditor.vue'
import TaskRunDetails from '@/modules/runs/TaskRunDetails.vue'
import AppModal from '@/shared/ui/AppModal.vue'
import PlanSummary from './PlanSummary.vue'

vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  deleteConversation: vi.fn<typeof deleteConversation>(),
  getTask: vi.fn<typeof getTask>(),
  loadExampleData: vi.fn<typeof loadExampleData>(),
  createTask: vi.fn<typeof createTask>(),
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
async function page(path = '/analysis/task-1') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/analysis/:id?', component: AnalysisView }],
  })
  await router.push(path)
  pinia = createPinia()
  wrapper = mount(AnalysisView, { global: { plugins: [router, pinia] } })
  await flushPromises()
  return wrapper
}
it('新对话Enter发送，换行、输入法选词和长按回车不发送', async () => {
  await page('/analysis')
  const input = wrapper.get('textarea')
  await input.setValue('你好')
  await input.trigger('keydown', { key: 'Enter' })
  expect(createTask).not.toHaveBeenCalled()
  const context = useAnalysisContextStore(pinia)
  context.context = {
    dataset_id: 'data-1',
    dataset_version_id: 'version-1',
    knowledge_version_ids: [],
    related_inputs: [],
    label: '测试数据',
  }
  await flushPromises()
  for (const options of [
    { shiftKey: true },
    { isComposing: true },
    { keyCode: 229 },
    { repeat: true },
  ]) {
    await input.trigger('keydown', { key: 'Enter', ...options })
  }
  expect(createTask).not.toHaveBeenCalled()
  await input.trigger('keydown', { key: 'Enter' })
  await flushPromises()
  expect(createTask).toHaveBeenCalledTimes(1)
})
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
  expect(wrapper.get('.plan-message').text()).toContain('2026-04-01 至 2026-06-30')
  expect(wrapper.get('.plan-message').text()).toContain('2026-07-01 至 2026-09-30')
  expect(wrapper.find('.plan-callout').exists()).toBe(false)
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
it('查询计划气泡展示SQL，仍须进入查询确认，不提供直接分析按钮', async () => {
  vi.mocked(getTask).mockResolvedValue({
    ...task,
    plan: {
      analysis_kind: 'source_query',
      definition: '查询订单',
      sql: 'SELECT amount FROM public.orders',
      tables: [{ schema_name: 'public', table_name: 'orders' }],
      limitations: [],
    },
  })
  await page()
  const bubble = wrapper.get('.plan-message')
  expect(bubble.text()).toContain('SELECT amount FROM public.orders')
  expect(bubble.text()).toContain('查看并确认查询')
  expect(bubble.text()).not.toContain('开始分析')
  expect(approveTask).not.toHaveBeenCalled()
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
    .find((item) => item.text() === '查看或调整')!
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

it('内部失败显示可理解摘要并能打开失败详情，不只抛错误码', async () => {
  vi.mocked(getTask).mockResolvedValue({
    ...task,
    status: 'failed',
    error_code: 'task_failed',
    steps: [],
  })
  await page()
  expect(wrapper.text()).toContain('分析处理出现内部错误')
  expect(wrapper.text()).toContain('已完成的步骤仍保留')
  expect(wrapper.get('[role="log"] .failure-message').text()).toContain('分析处理出现内部错误')
  expect(wrapper.find('.analysis-content > .n-alert').exists()).toBe(false)
  expect(wrapper.findComponent(TaskRunDetails).exists()).toBe(false)
  await wrapper
    .findAllComponents(NButton)
    .find((button) => button.text() === '查看失败详情')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.findComponent(TaskRunDetails).exists()).toBe(true)
})

const exampleData = {
  datasets: [
    {
      id: 'sales',
      name: '合成示例：销售订单',
      version_id: 'sv',
      status: 'ready' as const,
      purpose: '销售对比',
    },
    {
      id: 'metrics',
      name: '合成示例：经营指标',
      version_id: 'mv',
      status: 'ready' as const,
      purpose: '趋势预测',
    },
  ],
  primary_dataset_id: 'sales',
  primary_version_id: 'sv',
  questions: [
    { question: '比较合成销售的月度变化', dataset_id: 'sales', version_id: 'sv' },
    { question: '预测合成经营指标下一月走势', dataset_id: 'metrics', version_id: 'mv' },
  ],
}
it('示例资料只由显式点击载入，选问题仅填写并切换主表不发送', async () => {
  vi.mocked(loadExampleData).mockResolvedValue(exampleData)
  await page('/analysis')
  expect(loadExampleData).not.toHaveBeenCalled()
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '体验示例数据')!
    .trigger('click')
  await flushPromises()
  expect(useAnalysisContextStore(pinia).context).toMatchObject({
    dataset_id: 'sales',
    dataset_version_id: 'sv',
  })
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '预测合成经营指标下一月走势')!
    .trigger('click')
  expect(useAnalysisContextStore(pinia).context).toMatchObject({
    dataset_id: 'metrics',
    dataset_version_id: 'mv',
  })
  expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe(
    '预测合成经营指标下一月走势',
  )
  expect(createTask).not.toHaveBeenCalled()
  expect(approveTask).not.toHaveBeenCalled()
})
it('载入失败保留既有数据，允许再次显式载入', async () => {
  await page('/analysis')
  useAnalysisContextStore(pinia).context = {
    dataset_id: 'own',
    dataset_version_id: 'own-v',
    knowledge_version_ids: [],
    related_inputs: [],
    label: '我的数据',
  }
  await flushPromises()
  vi.mocked(loadExampleData)
    .mockRejectedValueOnce(new Error('示例资料暂不可用'))
    .mockResolvedValueOnce(exampleData)
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '载入并切换到示例资料')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('示例资料暂不可用')
  expect(useAnalysisContextStore(pinia).context?.dataset_id).toBe('own')
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '载入并切换到示例资料')!
    .trigger('click')
  await flushPromises()
  expect(loadExampleData).toHaveBeenCalledTimes(2)
  expect(useAnalysisContextStore(pinia).context?.dataset_id).toBe('sales')
})
it('示例载入期间用户已另选数据则不覆盖新选择', async () => {
  let finish!: (value: typeof exampleData) => void
  vi.mocked(loadExampleData).mockReturnValue(new Promise((resolve) => (finish = resolve)))
  await page('/analysis')
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '体验示例数据')!
    .trigger('click')
  useAnalysisContextStore(pinia).context = {
    dataset_id: 'own',
    dataset_version_id: 'own-v',
    knowledge_version_ids: [],
    related_inputs: [],
    label: '刚选择的数据',
  }
  finish(exampleData)
  await flushPromises()
  expect(useAnalysisContextStore(pinia).context?.dataset_id).toBe('own')
  expect(wrapper.text()).toContain('保留当前选择')
})

it('旧失败对话也可体验示例，载入不改旧绑定，点击问题才开启新对话且保留明示关联', async () => {
  vi.mocked(getTask).mockResolvedValue({ ...task, status: 'failed', error_code: 'task_failed' })
  const data = {
    ...exampleData,
    datasets: [
      ...exampleData.datasets,
      {
        id: 'refund',
        name: '合成示例：退款',
        version_id: 'rv',
        status: 'ready' as const,
        purpose: '净额关联',
      },
    ],
    questions: [
      {
        question: '按订单关联退款比较合成净销售额',
        dataset_id: 'sales',
        version_id: 'sv',
        related_inputs: [{ dataset_id: 'refund', version_id: 'rv' }],
      },
    ],
  }
  vi.mocked(loadExampleData).mockResolvedValue(data)
  await page()
  const original = useAnalysisContextStore(pinia).context?.dataset_id
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '示例体验')!
    .trigger('click')
  await flushPromises()
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '体验示例数据')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.vm.$router.currentRoute.value.path).toBe('/analysis/task-1')
  expect(useAnalysisContextStore(pinia).context?.dataset_id).toBe(original)
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '按订单关联退款比较合成净销售额')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.vm.$router.currentRoute.value.path).toBe('/analysis')
  expect(useAnalysisContextStore(pinia).context?.related_inputs).toEqual([
    { dataset_id: 'refund', version_id: 'rv' },
  ])
  expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe(
    '按订单关联退款比较合成净销售额',
  )
  expect(createTask).not.toHaveBeenCalled()
  expect(approveTask).not.toHaveBeenCalled()
})

it.each(['running', 'failed', 'succeeded'] as const)(
  '当前修订计划在%s中保留为只读聊天气泡',
  async (status) => {
    vi.mocked(getTask).mockResolvedValue({
      ...task,
      status,
      messages: [
        { id: 1, role: 'user', content: task.question, revision: 1, created_at: task.created_at },
        {
          id: 2,
          role: 'system',
          content: '分析计划已生成，请核对并确认执行。',
          revision: 1,
          created_at: task.created_at,
        },
      ],
    })
    await page()
    const bubble = wrapper.get('.plan-message')
    expect(bubble.text()).toContain('2026-04-01 至 2026-06-30')
    expect(bubble.text()).toContain('本轮分析使用以下计划。')
    expect(bubble.text()).not.toContain('开始分析')
    expect(bubble.text()).not.toContain('查看或调整')
    expect(approveTask).not.toHaveBeenCalled()
  },
)

it.each(['failed', 'awaiting_input'])(
  '在%s对话显示实际程序计算，结论尚未确认且无伪造报告链接',
  async (status) => {
    const calculation = {
      sample_count: 2,
      limitations: [],
      columns: {
        金额: {
          row_count: 2,
          numeric_count: 2,
          non_empty_count: 2,
          distinct_count: 1,
          sum: '0.00',
          excluded: { missing: 0, non_numeric: 0, non_finite: 0 },
          min: 0,
          max: 0,
          mean: 0,
          median: 0,
          std: 0,
          q1: 0,
          q2: 0,
          q3: 0,
        },
      },
    }
    vi.mocked(getTask).mockResolvedValue({
      ...task,
      status,
      plan: {
        analysis_kind: 'analytics',
        operation: 'describe',
        parameters: { columns: ['金额'] },
        evidence_ids: [],
        limitations: [],
      },
      messages: [
        {
          id: 1,
          role: 'system',
          content: '分析计划已生成，请核对并确认执行。',
          revision: 1,
          created_at: task.created_at,
        },
        {
          id: 2,
          role: 'assistant',
          content: '请明确业务订单的去重规则。',
          revision: 1,
          created_at: task.created_at,
        },
      ],
      steps: [
        {
          id: 'calc',
          step_no: 103,
          attempt_no: 1,
          kind: 'calculation',
          status: 'succeeded',
          error_code: null,
          error_message: null,
          output_payload: calculation,
          started_at: null,
          finished_at: null,
        },
      ],
    })
    await page()
    const bubble = wrapper.get('.calculation-message')
    expect(bubble.text()).toContain('已完成的计算（分析结论尚未确认）')
    expect(bubble.text()).toContain('0.00')
    expect(bubble.find('tbody tr').text()).toContain('2 / 2')
    expect(wrapper.text()).toContain('请明确业务订单的去重规则。')
    const bubbles = wrapper.findAll('.conversation-message')
    expect(bubbles.findIndex((item) => item.classes().includes('plan-message'))).toBeLessThan(
      bubbles.findIndex((item) => item.classes().includes('calculation-message')),
    )
    expect(
      bubbles.findIndex((item) => item.classes().includes('calculation-message')),
    ).toBeLessThan(bubbles.findIndex((item) => item.text().includes('请明确业务订单的去重规则。')))
    expect(bubble.find('a[href^="/reports"]').exists()).toBe(false)
  },
)

it('删除对话需确认，删除当前对话后返回新对话', async () => {
  await page()
  const button = wrapper.get('button[title="删除对话"]')
  await button.trigger('click')
  await flushPromises()
  expect(deleteConversation).not.toHaveBeenCalled()
  const confirm = Array.from(document.querySelectorAll('button')).find(
    (button) => button.textContent?.trim() === '删除',
  )
  expect(confirm).toBeTruthy()
  vi.mocked(listTasks).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  confirm!.click()
  await flushPromises()
  expect(deleteConversation).toHaveBeenCalledWith('task-1')
  expect(wrapper.vm.$route.path).toBe('/analysis')
  expect(wrapper.find('button[title="删除对话"]').exists()).toBe(false)
})
