import type { AnalyticsCalculation } from '@/modules/reports/api'
import type { Task } from './api'
const record = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value)
const count = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const finite = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value)
const nullableNumber = (value: unknown) => value === null || finite(value)
const decimalText = (value: unknown) =>
  typeof value === 'string' && /^[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(value)
const exclusions = (value: unknown) =>
  record(value) && ['missing', 'non_numeric', 'non_finite'].every((key) => count(value[key]))
const series = (value: unknown, decimal: boolean) =>
  Array.isArray(value) &&
  value.every(
    (item) =>
      record(item) &&
      typeof item.period === 'string' &&
      (decimal ? decimalText(item.value) : finite(item.value)),
  )
export function taskCalculation(task: Task | null): AnalyticsCalculation | null {
  if (
    !task ||
    !['failed', 'awaiting_input'].includes(task.status) ||
    task.plan?.analysis_kind !== 'analytics'
  )
    return null
  const step = (task.steps || [])
    .filter(
      (step) =>
        step.kind === 'calculation' &&
        step.status === 'succeeded' &&
        Math.floor(step.step_no / 100) === task.plan_revision,
    )
    .sort((a, b) => {
      const at = Date.parse(a.finished_at || a.started_at || ''),
        bt = Date.parse(b.finished_at || b.started_at || '')
      return Number.isFinite(at) && Number.isFinite(bt) && at !== bt
        ? bt - at
        : b.attempt_no - a.attempt_no || b.step_no - a.step_no
    })[0]
  const value = step?.output_payload
  if (
    !record(value) ||
    !count(value.sample_count) ||
    !Array.isArray(value.limitations) ||
    !value.limitations.every((item) => typeof item === 'string')
  )
    return null
  const operation = task.plan.operation
  let valid = false
  if (operation === 'group_sum')
    valid =
      typeof value.group_column === 'string' &&
      typeof value.value_column === 'string' &&
      (value.order === 'asc' || value.order === 'desc') &&
      count(value.excluded_count) &&
      decimalText(value.total) &&
      Array.isArray(value.groups) &&
      value.groups.length > 0 &&
      value.groups.every(
        (item) =>
          record(item) &&
          typeof item.name === 'string' &&
          count(item.count) &&
          decimalText(item.sum),
      )
  if (operation === 'describe')
    valid =
      record(value.columns) &&
      Object.keys(value.columns).length > 0 &&
      Object.values(value.columns).every(
        (column) =>
          record(column) &&
          count(column.row_count) &&
          count(column.numeric_count) &&
          exclusions(column.excluded) &&
          ['min', 'max', 'mean', 'median', 'std', 'q1', 'q2', 'q3'].every((key) =>
            nullableNumber(column[key]),
          ) &&
          ['non_empty_count', 'distinct_count'].every(
            (key) => column[key] === undefined || count(column[key]),
          ) &&
          (column.sum === undefined || column.sum === null || decimalText(column.sum)),
      )
  if (operation === 'correlation')
    valid =
      ['computed', 'not_computable'].includes(String(value.status)) &&
      (value.reason === null || typeof value.reason === 'string') &&
      exclusions(value.excluded) &&
      nullableNumber(value.pearson_r)
  if (operation === 'anomalies')
    valid =
      ['computed', 'not_computable'].includes(String(value.status)) &&
      exclusions(value.excluded) &&
      count(value.total) &&
      Array.isArray(value.items) &&
      value.items.every(
        (item) => record(item) && count(item.row_number) && typeof item.value === 'string',
      ) &&
      (value.thresholds === null ||
        (record(value.thresholds) &&
          ['q1', 'q3', 'iqr', 'lower', 'upper', 'multiplier'].every((key) =>
            finite((value.thresholds as Record<string, unknown>)[key]),
          )))
  if (operation === 'forecast')
    valid =
      count(value.period_count) &&
      typeof value.observed_truncated === 'boolean' &&
      series(value.observed, true) &&
      series(value.forecast, false) &&
      record(value.validation) &&
      count(value.validation.train_count) &&
      count(value.validation.holdout_count) &&
      ['ols', 'naive_last_value'].every((key) => {
        const metrics = (value.validation as Record<string, unknown>)[key]
        return record(metrics) && finite(metrics.mae) && finite(metrics.rmse)
      })
  return valid ? ({ ...value, operation } as AnalyticsCalculation) : null
}
