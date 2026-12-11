import { http, responseData } from '@/shared/http'
import type { Page } from '@/shared/types'
import type { Report } from '@/modules/reports/api'

export interface DashboardWidget {
  id: string
  report_policy?: 'pinned' | 'workflow_latest'
  workflow_id?: string | null
  report_id: string
  title: string
  kind: 'summary' | 'result' | 'trend'
  span: 1 | 2
}
export interface DashboardSpec {
  name: string
  widgets: DashboardWidget[]
}
export interface Dashboard extends DashboardSpec {
  id: string
  revision: number
  created_at: string
  updated_at: string
}
export interface DashboardDetail extends Dashboard {
  resolved_widgets: (DashboardWidget & {
    status: 'ready' | 'unavailable'
    report: Report | null
    resolved_report_id?: string | null
    workflow_name?: string | null
    workflow_run_id?: string | null
    workflow_revision?: number | null
    latest_run_status?: string | null
    reason?: string | null
  })[]
}
export const listDashboards = (page: number, q: string, signal?: AbortSignal) =>
  responseData(
    http.get<Page<Dashboard>>('/dashboards', { params: { page, q, page_size: 20 }, signal }),
  )
export const getDashboard = (id: string, signal?: AbortSignal) =>
  responseData(http.get<DashboardDetail>(`/dashboards/${id}`, { signal }))
export const createDashboard = (spec: DashboardSpec) =>
  responseData(http.post<Dashboard>('/dashboards', spec))
export const updateDashboard = (id: string, spec: DashboardSpec & { revision: number }) =>
  responseData(http.put<Dashboard>(`/dashboards/${id}`, spec))
export const deleteDashboard = (id: string) => responseData(http.delete<void>(`/dashboards/${id}`))
