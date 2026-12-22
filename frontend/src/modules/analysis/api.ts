import type { Page } from '@/shared/types'
import { http, responseData as data } from '@/shared/http'

export interface AgentServiceStatus {
  available: boolean
  reason: 'worker_offline' | null
}
export const getAgentServiceStatus = (signal?: AbortSignal) =>
  data(http.get<AgentServiceStatus>('/tasks/service-status', { signal }))

export interface SalesPlan {
  analysis_kind?: 'sales'
  metric_kind?: 'net_sales' | 'sales' | 'orders' | 'average_order' | 'refunds' | 'refund_rate'
  order_column?: string | null
  refund_column?: string | null
  dimension_columns?: string[]
  trend?: 'none' | 'day' | 'week' | 'month'
  metric: string
  definition: string
  date_column: string
  amount_column: string
  dimension_column: string | null
  currency: string
  baseline: { start: string; end: string }
  comparison: { start: string; end: string }
  filters: Record<string, string[]>
  evidence_ids: string[]
  limitations: string[]
  joins?: {
    version_id: string
    alias: string
    kind: 'lookup' | 'refund'
    left_key: string
    right_key: string
    amount_column: string | null
    refund_period_basis?: 'order_date'
  }[]
  subtract_columns?: string[]
}
export type AnalyticsOperation = 'group_sum' | 'describe' | 'correlation' | 'anomalies' | 'forecast'
export interface AnalyticsPlan {
  analysis_kind: 'analytics'
  operation: AnalyticsOperation
  parameters: {
    group_column?: string
    order?: 'asc' | 'desc'
    columns?: string[]
    x_column?: string
    y_column?: string
    column?: string
    date_column?: string
    value_column?: string
    frequency?: 'day' | 'week' | 'month'
    horizon?: number
  }
  evidence_ids: string[]
  limitations: string[]
}
export interface SourceQueryPlan {
  analysis_kind: 'source_query'
  sql: string
  definition: string
  tables: { schema_name: string; table_name: string }[]
  limitations: string[]
}
export type Plan = SalesPlan | AnalyticsPlan | SourceQueryPlan
export const analyticsMethodLabel: Record<AnalyticsOperation, string> = {
  group_sum: '分组求和',
  describe: '描述统计',
  correlation: '相关分析',
  anomalies: '异常检测',
  forecast: '趋势预测',
}
export interface Step {
  id: string
  step_no: number
  attempt_no: number
  kind: string
  status: string
  error_code: string | null
  error_message: string | null
  output_payload: Record<string, unknown> | null
  started_at: string | null
  finished_at: string | null
}
export interface Task {
  conversation_budget_exhausted?: boolean
  budget_cents?: number
  messages?: ChatMessage[]
  id: string
  question: string
  dataset_id: string
  dataset_version_id: string | null
  source_id?: string | null
  knowledge_version_ids: string[]
  status: string
  phase: string
  related_inputs: { dataset_id: string; version_id: string }[]
  plan_revision: number
  approved_revision: number | null
  plan: Plan | null
  result: {
    questions?: string[]
    conflicts?: string[]
    report_id?: string
    evidence?: unknown[]
  } | null
  error_code: string | null
  created_at: string
  steps?: Step[]
  usage?: {
    input_tokens: number
    output_tokens: number
    reported_calls: number
    model_calls: number
    complete: boolean
    cost_cents: number | null
    reserved_cost_cents?: number
    cost_complete?: boolean
  }
}
export interface ChatMessage {
  id: number
  role: 'user' | 'assistant' | 'system'
  content: string
  revision: number
  created_at: string
  report_id?: string
}
export interface TaskEvent {
  id: number
  type: string
  payload: Record<string, unknown>
  created_at: string
}
export const listTasks = (page = 1, signal?: AbortSignal, q = '', status = '', chatOnly = false) =>
  data(
    http.get<Page<Task>>('/tasks', {
      params: { page, page_size: 20, q, status: status || undefined, chat_only: chatOnly || undefined },
      signal,
    }),
  )
export const deleteConversation = (id: string) => http.delete(`/tasks/${id}/conversation`)
export const getTask = (id: string, signal?: AbortSignal) =>
  data(http.get<Task>(`/tasks/${id}`, { signal }))
export const createTask = (
  payload: {
    question: string
    dataset_id: string
    dataset_version_id?: string
    source_id?: string
    knowledge_version_ids: string[]
    related_inputs?: { dataset_id: string; version_id: string }[]
    budget_cents?: number
  },
  key: string,
) => data(http.post<Task>('/tasks', payload, { headers: { 'Idempotency-Key': key } }))
export const savePlan = (id: string, revision: number, plan: Plan) =>
  data(http.put<Task>(`/tasks/${id}/plan`, { revision, plan }))
export const approveTask = (id: string, revision: number) =>
  data(http.post<Task>(`/tasks/${id}/approve`, { revision }))
export const sendMessage = (id: string, revision: number, content: string, client_id: string) =>
  data(http.post<Task>(`/tasks/${id}/messages`, { revision, content, client_id }))
export const cancelTask = (id: string) => data(http.post<Task>(`/tasks/${id}/cancel`))
export const retryTask = (id: string) => data(http.post<Task>(`/tasks/${id}/retry`))
export const getEvents = (id: string, after = 0) =>
  data(http.get<TaskEvent[]>(`/tasks/${id}/events`, { params: { after } }))
export const statusLabel: Record<string, string> = {
  pending: '排队中',
  running: '执行中',
  awaiting_input: '等待补充',
  awaiting_approval: '等待确认',
  cancelling: '取消中',
  cancelled: '已取消',
  failed: '失败',
  succeeded: '已完成',
}
export const phaseLabel: Record<string, string> = {
  publishing: '生成报告',
  planning: '检索与规划',
  query_approval: '查询确认',
  approval: '计划确认',
  clarification: '补充信息',
  execution: '计算与复核',
  completed: '报告已发布',
}
export const stepLabel: Record<string, string> = {
  publication: '生成报告',
  retrieval: '知识检索',
  planning: '生成计划',
  calculation: '沙箱计算',
  validation: '独立核算',
  analysis: '分析结论',
  verification: '结论复核',
  repair: '修正结论',
}
export const eventLabel: Record<string, string> = {
  task_created: '创建任务',
  plan_updated: '更新计划',
  plan_approved: '确认计划',
  input_received: '收到补充',
  task_retried: '重试任务',
  cancel_requested: '请求取消',
  task_cancelled: '已取消',
  task_failed: '执行失败',
  model_usage: '模型用量',
  cost_reserved: '费用预留',
  cost_settled: '费用结算',
  report_ready: '发布报告',
  awaiting_input: '等待补充',
  awaiting_approval: '等待确认',
  chat_message: '对话消息',
  step_started: '开始步骤',
  step_succeeded: '步骤完成',
  step_failed: '步骤失败',
  evaluation_plan_approved: '确认评测计划',
  experiment_completed: '评测结束',
}

export interface ExampleData {
  datasets: {
    id: string
    name: string
    version_id: string
    status: 'ready'
    purpose: string
    row_count?: number
  }[]
  primary_dataset_id: string
  primary_version_id: string
  questions: {
    title?: string
    question: string
    dataset_id: string
    version_id: string
    related_inputs?: { dataset_id: string; version_id: string }[]
  }[]
}
export const loadExampleData = () => data(http.post<ExampleData>('/datasets/examples'))
