import { expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import DashboardsView from './DashboardsView.vue'
import { getDashboard, listDashboards, type DashboardDetail } from './api'
vi.mock('./api', () => ({
  getDashboard: vi.fn<typeof getDashboard>(),
  listDashboards: vi.fn<typeof listDashboards>(),
}))
it.each([
  { status: 'ready', reason: null, latest_run_status: 'failed', expected: '当前显示上次成功报告' },
  {
    status: 'unavailable',
    reason: 'workflow_no_success',
    latest_run_status: null,
    expected: '此工作流尚无成功报告。',
  },
  {
    status: 'unavailable',
    reason: 'report_unavailable',
    latest_run_status: 'succeeded',
    expected: '最新成功报告已不可用',
  },
])('跟随报告只展示后端实际状态 $reason', async (scenario) => {
  const report = { id: 'latest', title: '实际报告', created_at: '2026-12-11T00:00:00Z' }
  vi.mocked(getDashboard).mockResolvedValue({
    id: 'board',
    name: '验收看板',
    revision: 1,
    updated_at: '2026-12-11T00:00:00Z',
    widgets: [],
    resolved_widgets: [
      {
        id: 'widget',
        report_id: 'anchor',
        report_policy: 'workflow_latest',
        workflow_id: 'workflow',
        workflow_name: '真实工作流',
        kind: 'summary',
        span: 1,
        ...scenario,
        report: scenario.status === 'ready' ? report : null,
      },
    ],
  } as unknown as DashboardDetail)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/dashboards/:id?', component: DashboardsView }],
  })
  await router.push('/dashboards/board')
  const wrapper = mount(DashboardsView, {
    global: {
      plugins: [router],
      stubs: {
        WorkspaceLayout: { template: '<main><slot /></main>' },
        AppModal: true,
        DashboardWidget: { template: '<div>已验证报告内容</div>' },
      },
    },
  })
  await flushPromises()
  expect(wrapper.text()).toContain(scenario.expected)
  expect(wrapper.find('a[href="/reports/anchor"]').exists()).toBe(true)
  expect(wrapper.text().includes('已验证报告内容')).toBe(scenario.status === 'ready')
  wrapper.unmount()
})
