import { http, responseData as data } from '@/shared/http'
import type { Page } from '@/shared/types'
import type { SalesPlan, AnalyticsPlan } from '@/modules/analysis/api'
export interface Suite {
  id: string
  name: string
  job_count: number
  case_count: number
  created_at: string
}
export interface EvaluationCase {
  question: string
  dataset_id: string
  dataset_version_id: string
  knowledge_version_ids: string[]
  related_inputs?: { dataset_id: string; version_id: string }[]
  compare_rag?: boolean
  plan: SalesPlan | AnalyticsPlan
  expected_baseline?: string | null
  expected_comparison?: string | null
  expected_error_code?: string | null
  expected_error_message?: string | null
  expected_results?: Record<string, string | number | boolean | null>
  min_cited_sources?: number
  forbidden_claims?: string[]
}
export interface Score {
  case_index: number
  rag: boolean
  mode: string
  task_id: string
  status: string
  correct: boolean | null
  checks: {
    numeric_passed: boolean
    evidence_passed: boolean
    claim_rules_passed: boolean
    different_fields: string[]
  }
  model_calls: number
  tool_calls: number
  seconds: number | null
  cost_cents: number | null
}
export interface EvaluationResult {
  id: string
  suite_id: string
  request_key: string
  suite_name: string
  scores: Score[]
  expected_jobs: number
  summary: Record<string, { total: number; correct: number; finished: number }>
  configurations: Record<string, { total: number; correct: number; finished: number }>
  collaboration?: CollaborationSummary
}
export type RepairOutcome = 'published' | 'failed' | 'interrupted' | 'in_progress' | 'superseded'
export interface CollaborationGroups {
  execution_groups: number
  reviewed_groups: number
  first_verification_rejected_groups: number
  first_verification_unknown_groups: number
  reported_issue_count: number
  reported_issue_categories: Record<string, number>
  repair_step_attempts: number
  repair_step_failures: number
  verification_step_failures: number
  infrastructure_failed_step_attempts: number
  repair_outcomes: Record<RepairOutcome, number>
}
export interface CollaborationPairs {
  timing_basis: 'task_wall_clock' | 'summed_step_durations'
  successful_pairs: number
  timed_pairs: number
  single_mean_seconds: number | null
  dual_mean_seconds: number | null
  mean_extra_seconds: number | null
  relative_extra_seconds: number | null
  mean_extra_model_calls: number | null
  mean_extra_tool_calls: number | null
}
export interface PairedQuality {
  total_pairs: number
  completed_pairs: number
  pending_pairs: number
  unpaired_cases: number
  both_passed: number
  single_only_passed: number
  dual_only_passed: number
  both_failed: number
  cancelled_pairs?: number
  infrastructure_pairs: number
  successful_timing_pairs: number
  pair_coverage: number | null
  quality_pairs?: number
}
export interface CollaborationSummary {
  paired_quality?: PairedQuality
  source: 'persisted_task_steps'
  issue_interpretation: 'verifier_reported_not_expert_confirmed'
  timing_basis: 'task_started_to_finished_including_retry_gaps'
  dual_tasks_first_review_rejected: number
  dual_tasks_repair_attempted: number
  initial_execution: CollaborationGroups
  all_execution_history: CollaborationGroups
  paired_wall_clock: CollaborationPairs
  paired_without_retries: CollaborationPairs
  infrastructure_failures: { single: number; dual: number }
}
export const readSuite = (id: string) =>
  data(http.get<{ name: string; cases: EvaluationCase[] }>(`/evaluations/${id}`))

export const listSuites = (page = 1) =>
  data(http.get<Page<Suite>>('/evaluations', { params: { page } }))

export const createSuite = (name: string, cases: EvaluationCase[]) =>
  data(http.post<Suite>('/evaluations', { name, cases }))

export const startEvaluation = (id: string, key: string) =>
  data(
    http.post<{ id: string }>(
      `/evaluations/${id}/runs`,
      {},
      {
        headers: { 'Idempotency-Key': key },
      },
    ),
  )

export const getEvaluation = (id: string) =>
  data(http.get<EvaluationResult>(`/evaluations/runs/${id}`))

export const listEvaluations = (id: string) =>
  data(http.get<{ id: string; created_at: string }[]>(`/evaluations/${id}/runs`))
