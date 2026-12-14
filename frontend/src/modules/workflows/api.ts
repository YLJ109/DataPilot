import { http, responseData as data } from '@/shared/http'

export type VersionPolicy = 'pinned' | 'latest_ready' | 'refresh_source'
export interface RollingPeriod {
  unit: 'day' | 'week' | 'month'
  count: number
  timezone: 'UTC' | 'Asia/Shanghai'
}
export interface SourceRefresh {
  source_id: string
  snapshot_id: string
  sql: string
  tables: { schema_name: string; table_name: string }[]
  created_at: string
}
export interface Workflow {
  id: string
  name: string
  source_task_id: string
  source_plan_revision: number
  template: {
    related_inputs?: { dataset_id: string; version_id: string }[]
    version_policy?: VersionPolicy
    rolling_period?: RollingPeriod | null
    source_refresh?: SourceRefresh
    period_anchor?: string
    resolved_version_id?: string
    source_report_id: string
    dataset_version_id: string
    question: string
    plan: Record<string, unknown>
  }
  revision: number
  version_policy: VersionPolicy
  interval_minutes: number
  max_runs: number
  budget_cents: number
  run_count: number
  status: 'active' | 'paused' | 'exhausted' | 'archived'
  execution_authorized: boolean
  next_run_at: string | null
  created_at: string
  missed_interval_policy: 'coalesce'
}

export interface WorkflowRun {
  id: string
  workflow_id: string
  workflow_revision: number
  template: Workflow['template'] & { budget_cents: number }
  due_at: string
  status: 'queued' | 'dispatching' | 'dispatched' | 'failed'
  task_id: string | null
  error_code: string | null
  created_at: string
}

export interface WorkflowInput {
  rolling_period?: RollingPeriod | null
  version_policy?: VersionPolicy
  name: string
  source_task_id: string
  interval_minutes: number
  max_runs: number
  budget_cents: number
  execution_authorized: boolean
}

export const workflowStatus = {
  active: '已启用',
  paused: '已暂停',
  exhausted: '次数已用完',
  archived: '已归档',
}
export const runStatus = {
  queued: '等待创建任务',
  dispatching: '正在创建任务',
  dispatched: '任务已创建',
  failed: '任务创建失败',
}
export function dispatchError(code: string) {
  const messages: Record<string, string> = {
    workflow_columns_changed: '最新版本字段与已确认计划不匹配，未创建分析任务',
    workflow_version_policy_unsupported: '此计划不支持所选数据策略',
    workflow_period_invalid: '期间配置无效，未创建分析任务',
    workflow_rolling_period_unsupported: '滚动期间仅适用于没有关联数据的销售对比计划',
    workflow_source_refresh_unavailable: '已确认的数据源查询不可用，请核对连接与来源快照',
    task_queue_full: '未结束任务已达到上限',
    dataset_unavailable: '固定数据版本已不可用',
    knowledge_not_found: '固定知识版本不存在',
    pricing_unavailable: '未配置模型价格，无法使用金额预算',
    workflow_not_authorized: '该运行没有执行授权',
    workflow_dispatch_failed: '创建任务时发生异常，请检查服务状态',
    idempotency_conflict: '运行标识与已有任务内容不一致',
  }
  return messages[code] || `任务创建失败，错误标识：${code}`
}
export const listWorkflows = () => data(http.get<Workflow[]>('/workflows'))
export const getWorkflow = (id: string) => data(http.get<Workflow>(`/workflows/${id}`))
export const createWorkflow = (body: WorkflowInput) => data(http.post<Workflow>('/workflows', body))
export const updateWorkflow = (
  id: string,
  body: Omit<WorkflowInput, 'source_task_id' | 'execution_authorized'>,
) => data(http.patch<Workflow>(`/workflows/${id}`, body))
export const pauseWorkflow = (id: string) => data(http.post<Workflow>(`/workflows/${id}/pause`))
export const resumeWorkflow = (id: string) =>
  data(http.post<Workflow>(`/workflows/${id}/resume`, { execution_authorized: true }))
export const runWorkflow = (id: string, key: string) =>
  data(
    http.post<WorkflowRun>(
      `/workflows/${id}/run-now`,
      { execution_authorized: true },
      { headers: { 'Idempotency-Key': key } },
    ),
  )
export const archiveWorkflow = (id: string) => data(http.delete<void>(`/workflows/${id}`))
export const listWorkflowRuns = (id: string, page: number) =>
  data(http.get<WorkflowRun[]>(`/workflows/${id}/runs`, { params: { page } }))
export const getWorkflowSource = (id: string) =>
  data(
    http.get<{
      id: string
      status: string
      review_mode: string
      plan_revision: number
      approved_revision: number | null
      result: { report_id?: string } | null
      plan: object | null
      related_inputs?: { dataset_id: string; version_id: string }[]
    }>(`/tasks/${id}`),
  )

function hasNoRelated(related: unknown[] | undefined) {
  return Array.isArray(related) && related.length === 0
}
export function supportsRolling(plan: object | null, related: unknown[] | undefined) {
  return (
    !!plan &&
    hasNoRelated(related) &&
    (!('analysis_kind' in plan) || plan.analysis_kind === 'sales') &&
    'baseline' in plan &&
    'comparison' in plan
  )
}
export function supportsLatestReady(
  plan: object | null,
  related: unknown[] | undefined,
  rolling = false,
) {
  return (
    !!plan &&
    hasNoRelated(related) &&
    (('analysis_kind' in plan && plan.analysis_kind === 'analytics') ||
      (rolling && supportsRolling(plan, related)))
  )
}
export function supportsSourceRefresh(
  plan: object | null,
  related: unknown[] | undefined,
  recipe: { source_id: string | null } | undefined,
) {
  return (
    !!plan &&
    hasNoRelated(related) &&
    !!recipe?.source_id &&
    (('analysis_kind' in plan && plan.analysis_kind === 'analytics') ||
      supportsRolling(plan, related))
  )
}
export const versionPolicyLabel = (policy: VersionPolicy) =>
  ({ pinned: '固定版本', latest_ready: '最新可用版本', refresh_source: '每次刷新数据库' })[policy]
