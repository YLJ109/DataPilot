import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, h } from 'vue'
import { listWorkflows, type Workflow } from '@/modules/workflows/api'
import { ApiError } from '@/shared/errors'
import { listReports } from '@/modules/reports/api'
import {
  createDashboard,
  deleteDashboard,
  getDashboard,
  listDashboards,
  updateDashboard,
  type DashboardDetail,
} from './api'
import { useDashboards } from './useDashboards'

vi.mock('./api', () => ({
  createDashboard: vi.fn<typeof createDashboard>(),
  deleteDashboard: vi.fn<typeof deleteDashboard>(),
  getDashboard: vi.fn<typeof getDashboard>(),
  listDashboards: vi.fn<typeof listDashboards>(),
  updateDashboard: vi.fn<typeof updateDashboard>(),
}))
vi.mock('@/modules/workflows/api', () => ({ listWorkflows: vi.fn<typeof listWorkflows>() }))
vi.mock('@/modules/reports/api', () => ({ listReports: vi.fn<typeof listReports>() }))
let wrapper: VueWrapper
let state: ReturnType<typeof useDashboards>
const dashboard = (): DashboardDetail => ({
  id: 'board-1',
  name: '既有看板',
  revision: 1,
  created_at: '2026-12-11T00:00:00Z',
  updated_at: '2026-12-11T00:00:00Z',
  widgets: [
    { id: 'widget-1', report_id: 'report-1', title: '第一张', kind: 'summary', span: 1 },
    { id: 'widget-2', report_id: 'report-2', title: '第二张', kind: 'result', span: 1 },
  ],
  resolved_widgets: [],
})
beforeEach(() => {
  vi.mocked(listWorkflows).mockResolvedValue([])
  vi.mocked(listDashboards).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(getDashboard).mockResolvedValue(dashboard())
  vi.mocked(listReports).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
async function setup(path = '/dashboards') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/dashboards/:id?', component: { render: () => null } }],
  })
  await router.push(path)
  wrapper = mount(
    defineComponent({
      setup() {
        state = useDashboards()
        return () => h('div')
      },
    }),
    { global: { plugins: [router] } },
  )
  await flushPromises()
  return router
}

it('409保留编辑内容，明确读取新revision后才允许按当前内容重试', async () => {
  await setup('/dashboards/board-1')
  state.openEditor(state.detail.value!)
  state.draft.value.name = '本地保留内容'
  state.moveWidget(1, -1)
  vi.mocked(updateDashboard).mockRejectedValueOnce(
    new ApiError(409, 'revision_conflict', 'conflict'),
  )
  await state.save()
  expect(state.editorOpen.value).toBe(true)
  expect(state.conflict.value).toBe(true)
  expect(state.draft.value.name).toBe('本地保留内容')
  expect(state.draft.value.widgets[0]!.id).toBe('widget-2')
  vi.mocked(getDashboard).mockResolvedValueOnce({
    ...dashboard(),
    revision: 2,
    name: '服务器新名称',
    widgets: [],
  })
  await state.rebaseRevision()
  expect(state.editing.value!.revision).toBe(2)
  expect(state.draft.value.widgets).toHaveLength(2)
  expect(state.draft.value.name).toBe('本地保留内容')
  expect(state.revisionNotice.value).toContain('替换')
  vi.mocked(updateDashboard).mockResolvedValue({ ...dashboard(), revision: 3 })
  await state.save()
  expect(updateDashboard).toHaveBeenLastCalledWith(
    'board-1',
    expect.objectContaining({ name: '本地保留内容', revision: 2 }),
  )
})

it('组件报告、显示类型、宽度和上下顺序使用同一份真实保存请求', async () => {
  await setup()
  const record = dashboard()
  state.openEditor(record)
  state.moveWidget(0, 1)
  state.draft.value.widgets[0]!.span = 2
  state.draft.value.widgets[0]!.kind = 'trend'
  vi.mocked(updateDashboard).mockResolvedValue({ ...record, revision: 2 })
  await state.save()
  const payload = vi.mocked(updateDashboard).mock.calls[0]![1]
  expect(payload.widgets.map((item) => item.id)).toEqual(['widget-2', 'widget-1'])
  expect(payload.widgets[0]).toMatchObject({ report_id: 'report-2', kind: 'trend', span: 2 })
  expect(record.widgets[0]!.id).toBe('widget-1')
})

it('新建空看板不填造报告组件，未选择报告的组件不能保存', async () => {
  await setup()
  state.openEditor()
  state.draft.value.name = '空看板'
  expect(state.draft.value.widgets).toEqual([])
  expect(state.validDraft.value).toBe(true)
  vi.mocked(createDashboard).mockResolvedValue({ ...dashboard(), id: 'new', widgets: [] })
  await state.save()
  expect(createDashboard).toHaveBeenCalledWith({ name: '空看板', widgets: [] })
  state.openEditor()
  state.draft.value.name = '待配置'
  state.addWidget()
  expect(state.validDraft.value).toBe(false)
  await state.save()
  expect(createDashboard).toHaveBeenCalledTimes(1)
})

it('快速切换时旧详情响应不覆盖当前看板，删除成功返回列表', async () => {
  const router = await setup('/dashboards/board-1')
  let resolveOld!: (value: DashboardDetail) => void
  vi.mocked(getDashboard).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveOld = resolve
      }),
  )
  const old = state.load()
  vi.mocked(getDashboard).mockResolvedValueOnce({ ...dashboard(), id: 'board-2', name: '当前看板' })
  await router.push('/dashboards/board-2')
  await flushPromises()
  resolveOld({ ...dashboard(), name: '过时响应' })
  await old
  expect(state.detail.value!.name).toBe('当前看板')
  state.removeTarget.value = state.detail.value
  vi.mocked(deleteDashboard).mockResolvedValue(undefined)
  await state.remove()
  expect(deleteDashboard).toHaveBeenCalledWith('board-2')
  expect(router.currentRoute.value.path).toBe('/dashboards')
})

it('看板搜索和报告选择分页均调用服务端，快速搜索不回填过时选项', async () => {
  await setup()
  state.page.value = 2
  await flushPromises()
  state.search.value = '经营看板'
  state.submitSearch()
  await flushPromises()
  expect(listDashboards).toHaveBeenLastCalledWith(1, '经营看板', expect.any(AbortSignal))
  let resolveOld!: (value: Awaited<ReturnType<typeof listReports>>) => void
  vi.mocked(listReports).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveOld = resolve
      }),
  )
  const old = state.loadReports(true, '旧搜索')
  const report = {
    id: 'new-report',
    task_id: 'task',
    title: '当前报告',
    status: 'published',
    plan_revision: 1,
    created_at: '2026-12-11T00:00:00Z',
  }
  vi.mocked(listReports).mockResolvedValueOnce({
    items: [report],
    total: 30,
    page: 1,
    page_size: 20,
  })
  await state.loadReports(true, '新搜索')
  resolveOld({
    items: [{ ...report, id: 'old-report', title: '过时报告' }],
    total: 1,
    page: 1,
    page_size: 20,
  })
  await old
  expect(state.reportOptions.value).toEqual([{ value: 'new-report', label: '当前报告' }])
  state.reportPage.value = 2
  await state.loadReports()
  expect(listReports).toHaveBeenLastCalledWith(2, '新搜索', expect.any(AbortSignal))
})

it('组件默认固定，跟随必须选择工作流，切换报告清除关联', async () => {
  await setup()
  state.openEditor()
  state.addWidget()
  const widget = state.draft.value.widgets[0]!
  expect(widget.report_policy).toBe('pinned')
  state.draft.value.name = '真实来源'
  state.changeReport(0, 'report-1')
  state.changePolicy(0, 'workflow_latest')
  expect(state.validDraft.value).toBe(false)
  await state.save()
  expect(createDashboard).not.toHaveBeenCalled()
  widget.workflow_id = 'workflow-1'
  expect(state.validDraft.value).toBe(true)
  vi.mocked(createDashboard).mockResolvedValue(dashboard())
  await state.save()
  expect(createDashboard).toHaveBeenCalledWith(
    expect.objectContaining({
      widgets: [
        expect.objectContaining({
          report_id: 'report-1',
          workflow_id: 'workflow-1',
          report_policy: 'workflow_latest',
        }),
      ],
    }),
  )
  state.changeReport(0, 'report-2')
  expect(widget.report_policy).toBe('pinned')
  expect(widget.workflow_id).toBeNull()
})
it('工作流选项仅包含同一锚点且未归档记录，接口失败显示明确错误', async () => {
  await setup()
  vi.mocked(listWorkflows).mockResolvedValue([
    {
      id: 'same',
      name: '本报告工作流',
      status: 'paused',
      template: { source_report_id: 'report-1' },
    },
    { id: 'other', name: '他报告', status: 'active', template: { source_report_id: 'report-2' } },
    {
      id: 'archived',
      name: '已归档',
      status: 'archived',
      template: { source_report_id: 'report-1' },
    },
  ] as Workflow[])
  await state.loadWorkflows()
  expect(state.workflowOptions('report-1')).toEqual([{ label: '本报告工作流', value: 'same' }])
  vi.mocked(listWorkflows).mockRejectedValue(new Error('工作流服务不可用'))
  await state.loadWorkflows()
  expect(state.workflowsError.value).toBe('工作流服务不可用')
})
