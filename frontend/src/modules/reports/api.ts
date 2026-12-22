import { saveBlob } from '@/shared/download'
import { http, responseData as data, toApiError } from '@/shared/http'
import type { Page } from '@/shared/types'
import type { SalesPlan, AnalyticsPlan } from '@/modules/analysis/api'

export interface NumericExclusions {
  missing: number
  non_numeric: number
  non_finite: number
}
export interface ColumnStatistics {
  non_empty_count?: number
  distinct_count?: number
  sum?: string | null
  row_count: number
  numeric_count: number
  excluded: NumericExclusions
  min: number | null
  max: number | null
  mean: number | null
  median: number | null
  std: number | null
  q1: number | null
  q2: number | null
  q3: number | null
}
export interface DescribeResult {
  sample_count: number
  columns: Record<string, ColumnStatistics>
  limitations: string[]
}
export interface CorrelationResult {
  status: 'computed' | 'not_computable'
  reason: string | null
  sample_count: number
  excluded: NumericExclusions
  pearson_r: number | null
  limitations: string[]
}
export interface AnomaliesResult {
  status: 'computed' | 'not_computable'
  reason: string | null
  sample_count: number
  excluded: NumericExclusions
  thresholds: null | {
    q1: number
    q3: number
    iqr: number
    lower: number
    upper: number
    multiplier: number
  }
  total: number
  items: { row_number: number; value: string }[]
  limitations: string[]
}
export interface ForecastResult {
  sample_count: number
  period_count: number
  observed: { period: string; value: string }[]
  observed_truncated: boolean
  validation: {
    train_count: number
    holdout_count: number
    split: string
    ols: { mae: number; rmse: number }
    naive_last_value: { mae: number; rmse: number }
  }
  forecast: { period: string; value: number }[]
  model: { method: string; intercept: number; slope: number }
  limitations: string[]
}
export interface GroupSumResult {
  group_column: string
  value_column: string
  order: 'asc' | 'desc'
  groups: { name: string; sum: string; count: number }[]
  total: string
  sample_count: number
  excluded_count: number
  limitations: string[]
}
export type AnalyticsCalculation =
  | (GroupSumResult & { operation: 'group_sum' })
  | (DescribeResult & { operation: 'describe' })
  | (CorrelationResult & { operation: 'correlation' })
  | (AnomaliesResult & { operation: 'anomalies' })
  | (ForecastResult & { operation: 'forecast' })

export interface Group {
  name: string
  baseline: string | null
  comparison: string | null
  delta: string | null
  contribution: string | null
}
export interface SourceQueryEvidence {
  source_id: string | null
  snapshot_id: string
  sql: string
  tables: { schema_name: string; table_name: string }[]
  created_at: string
}
export interface SalesReportContent {
  source_query?: SourceQueryEvidence
  analysis_kind?: 'sales'
  question: string
  dataset_version_id: string
  source_sha256: string
  plan: SalesPlan
  calculation: SalesCalculation
  analysis: {
    title: string
    claims: { text: string; kind: string; result_refs: string[]; evidence_ids: string[] }[]
  }
  evidence: { id: string; version_id: string; content: string }[]
  validation: {
    passed: boolean
    checks: Record<string, boolean>
    method?: string
    coverage?: string
    limitations?: string[]
  }
  verification: { status: string }
  cost_cents: number | null
}
export interface AnalyticsReportContent extends Omit<
  SalesReportContent,
  'analysis_kind' | 'plan' | 'calculation'
> {
  analysis_kind: 'analytics'
  plan: AnalyticsPlan
  calculation: GroupSumResult | DescribeResult | CorrelationResult | AnomaliesResult | ForecastResult
}
export interface SalesCalculation {
  baseline_total: string | null
  comparison_total: string | null
  delta: string | null
  metric_kind?: string
  unit?: string
  statistics?: Record<string, Record<string, string | number | null>>
  trend?: { period: string; start: string; value: string | null }[]
  growth_rate: string | null
  currency: string
  groups: Group[]
}
export interface Report {
  id: string
  task_id: string
  title: string
  status: string
  plan_revision: number
  created_at: string
  content?: SalesReportContent | AnalyticsReportContent
}
export const listReports = (page: number, q: string, signal?: AbortSignal) =>
  data(http.get<Page<Report>>('/reports', { params: { page, q, page_size: 20 }, signal }))

export const getReport = (id: string, signal?: AbortSignal) =>
  data(http.get<Report>(`/reports/${id}`, { signal }))

export async function exportReport(id: string, format: 'html' | 'csv' | 'json') {
  try {
    const response = await http.get<Blob>(`/reports/${id}/export`, {
      params: { format },
      responseType: 'blob',
    })
    saveBlob(response.data, `report-${id}.${format}`)
  } catch (error) {
    throw toApiError(error)
  }
}
