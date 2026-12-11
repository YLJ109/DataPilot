import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { ApiError } from '@/shared/errors'
import { getReport, listReports, type Report } from '@/modules/reports/api'
import {
  getWorkflowSource,
  listWorkflows,
  createWorkflow,
  runWorkflow,
  type Workflow,
  type WorkflowRun,
} from './api'
import { useWorkflows } from './useWorkflows'

vi.mock('@/modules/reports/api', () => ({
  listReports: vi.fn<typeof listReports>(),
  getReport: vi.fn<typeof getReport>(),
}))
vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  listWorkflows: vi.fn<typeof import('./api').listWorkflows>(),
  createWorkflow: vi.fn<typeof import('./api').createWorkflow>(),
  updateWorkflow: vi.fn<typeof import('./api').updateWorkflow>(),
  pauseWorkflow: vi.fn<typeof import('./api').pauseWorkflow>(),
  resumeWorkflow: vi.fn<typeof import('./api').resumeWorkflow>(),
  runWorkflow: vi.fn<typeof import('./api').runWorkflow>(),
  archiveWorkflow: vi.fn<typeof import('./api').archiveWorkflow>(),
  listWorkflowRuns: vi.fn<typeof import('./api').listWorkflowRuns>(),
  getWorkflowSource: vi.fn<typeof import('./api').getWorkflowSource>(),
}))

let wrapper: VueWrapper
let state: ReturnType<typeof useWorkflows>
const workflow: Workflow = {
  id: 'flow',
  name: '销售复核',
  source_task_id: 'task',
  source_plan_revision: 1,
  template: {
    source_report_id: 'report',
    dataset_version_id: 'version',
    question: '销售变化',
    plan: {},
  },
  revision: 1,
  version_policy: 'pinned',
  interval_minutes: 60,
  max_runs: 10,
  budget_cents: 0,
  run_count: 0,
  status: 'paused',
  execution_authorized: false,
  next_run_at: null,
  created_at: '2026-12-11T00:00:00Z',
  missed_interval_policy: 'coalesce',
}
const report: Report = {
  id: 'report',
  task_id: 'task',
  title: '真实报告',
  status: 'published',
  plan_revision: 1,
  created_at: '2026-12-11T00:00:00Z',
}

beforeEach(async () => {
  vi.mocked(listWorkflows).mockResolvedValue([])
  vi.mocked(listReports).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  wrapper = mount(
    defineComponent({
      setup() {
        state = useWorkflows()
        return () => null
      },
    }),
  )
  await flushPromises()
})
afterEach(() => {
  wrapper.unmount()
  vi.resetAllMocks()
})

it('来源报告搜索与分页请求真实后端，不把当前20条做假筛选', async () => {
  state.reportSearch.value = '销售'
  vi.mocked(listReports).mockResolvedValueOnce({
    items: [report],
    total: 45,
    page: 1,
    page_size: 20,
  })
  await state.loadReports(1, true)
  expect(listReports).toHaveBeenLastCalledWith(1, '销售')
  expect(state.reportTotal.value).toBe(45)
  vi.mocked(listReports).mockResolvedValueOnce({
    items: [{ ...report, id: 'second-page' }],
    total: 45,
    page: 2,
    page_size: 20,
  })
  await state.loadReports(2)
  expect(listReports).toHaveBeenLastCalledWith(2, '销售')
  expect(state.reports.value[0]?.id).toBe('second-page')
  expect(state.reportPage.value).toBe(2)
})

it('来源任务必须当前成功双Agent且计划已确认，失效选择会清除可提交任务', async () => {
  vi.mocked(getReport).mockResolvedValue(report)
  const source = {
    id: 'task',
    status: 'succeeded',
    review_mode: 'dual',
    plan_revision: 1,
    approved_revision: 1,
    result: { report_id: report.id },
    plan: {},
  }
  vi.mocked(getWorkflowSource).mockResolvedValueOnce(source)
  await state.selectReport(report.id)
  expect(state.sourceTaskId.value).toBe('task')
  vi.mocked(getWorkflowSource).mockResolvedValueOnce({ ...source, review_mode: 'single' })
  await state.selectReport(report.id)
  expect(state.sourceTaskId.value).toBeNull()
  expect(state.editorError.value).toContain('双Agent')
})

it('默认保存为暂停，未选择来源不得创建，不能将未授权保存当成启用', async () => {
  state.openCreate()
  await flushPromises()
  state.form.name = '固定销售复核'
  await state.save()
  expect(createWorkflow).not.toHaveBeenCalled()
  state.sourceTaskId.value = 'task'
  vi.mocked(createWorkflow).mockResolvedValue(workflow)
  await state.save()
  expect(createWorkflow).toHaveBeenCalledWith(
    expect.objectContaining({
      execution_authorized: false,
      source_task_id: 'task',
      budget_cents: 0,
    }),
  )
  expect(state.notice.value).toContain('暂停')
})

it('立即运行要求勾选授权，网络失败重试沿用同一幂等标识', async () => {
  state.openAction('run', workflow)
  await state.confirmAction()
  expect(runWorkflow).not.toHaveBeenCalled()
  state.actionAuthorized.value = true
  vi.mocked(runWorkflow).mockRejectedValueOnce(
    new ApiError(null, 'network_error', '连接异常，请核对历史'),
  )
  await state.confirmAction()
  const key = vi.mocked(runWorkflow).mock.calls[0]?.[1]
  expect(key).toBeTruthy()
  const run: WorkflowRun = {
    id: 'run',
    workflow_id: workflow.id,
    workflow_revision: 1,
    template: { ...workflow.template, budget_cents: 0 },
    due_at: '2026-12-11T00:00:00Z',
    status: 'queued',
    task_id: null,
    error_code: null,
    created_at: '2026-12-11T00:00:00Z',
  }
  vi.mocked(runWorkflow).mockResolvedValueOnce(run)
  await state.confirmAction()
  expect(runWorkflow).toHaveBeenLastCalledWith(workflow.id, key)
  expect(state.notice.value).toContain('等待创建任务')
  expect(state.notice.value).not.toContain('分析完成')
})

it('列表加载错误保留真实错误，不生成伪造的工作流记录', async () => {
  vi.mocked(listWorkflows).mockRejectedValueOnce(new Error('服务不可用'))
  await state.load()
  expect(state.error.value).toBe('服务不可用')
  expect(state.items.value).toEqual([])
})

it('最新可用版本只对无关联的通用计划开放，切换来源恢复固定策略', async () => {
  vi.mocked(getReport).mockResolvedValue(report)
  const source = {
    id: 'task',
    status: 'succeeded',
    review_mode: 'dual',
    plan_revision: 1,
    approved_revision: 1,
    result: { report_id: report.id },
    plan: { analysis_kind: 'analytics' },
    related_inputs: [],
  }
  vi.mocked(getWorkflowSource).mockResolvedValue(source)
  await state.selectReport(report.id)
  expect(state.canUseLatest.value).toBe(true)
  state.form.version_policy = 'latest_ready'
  state.form.name = '最新快照复核'
  vi.mocked(createWorkflow).mockResolvedValue(workflow)
  await state.save()
  expect(createWorkflow).toHaveBeenCalledWith(
    expect.objectContaining({ version_policy: 'latest_ready', execution_authorized: false }),
  )
  await state.selectReport(null)
  expect(state.form.version_policy).toBe('pinned')
  expect(state.canUseLatest.value).toBe(false)
  vi.mocked(getWorkflowSource).mockResolvedValue({
    ...source,
    related_inputs: [{ dataset_id: 'related', version_id: 'v' }],
  })
  await state.selectReport(report.id)
  expect(state.canUseLatest.value).toBe(false)
  state.form.version_policy = 'latest_ready'
  vi.mocked(createWorkflow).mockClear()
  await state.save()
  expect(createWorkflow).not.toHaveBeenCalled()
  expect(state.editorError.value).toContain('没有关联数据')
})
