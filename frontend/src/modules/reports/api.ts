import { saveBlob } from '@/shared/download'
import { http, responseData as data, toApiError } from '@/shared/http'
import type { Page } from '@/shared/types'
import type { Plan } from '@/modules/analysis/api'

export interface Group {
  name: string
  baseline: string | null
  comparison: string | null
  delta: string | null
  contribution: string | null
}
export interface Report {
  id: string
  task_id: string
  title: string
  status: string
  plan_revision: number
  created_at: string
  content?: {
    question: string
    dataset_version_id: string
    source_sha256: string
    plan: Plan
    calculation: {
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
    analysis: {
      title: string
      claims: { text: string; kind: string; result_refs: string[]; evidence_ids: string[] }[]
    }
    evidence: { id: string; version_id: string; content: string }[]
    validation: { passed: boolean; checks: Record<string, boolean> }
    verification: { status: string }
    cost_cents: number | null
  }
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
