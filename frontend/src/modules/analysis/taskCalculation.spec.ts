import { expect, it } from 'vitest'
import { taskCalculation } from './taskCalculation'
import type { Task, Step, AnalyticsPlan } from './api'
export const describeCalculation = {
  sample_count: 2,
  limitations: [],
  columns: {
    金额: {
      row_count: 2,
      numeric_count: 2,
      non_empty_count: 2,
      distinct_count: 1,
      sum: '0.00',
      excluded: { missing: 0, non_numeric: 0, non_finite: 0 },
      min: 0,
      max: 0,
      mean: 0,
      median: 0,
      std: 0,
      q1: 0,
      q2: 0,
      q3: 0,
    },
  },
}
const plan: AnalyticsPlan = {
  analysis_kind: 'analytics',
  operation: 'describe',
  parameters: { columns: ['金额'] },
  evidence_ids: [],
  limitations: [],
}
const step = (revision = 4, attempt = 1, output = describeCalculation): Step => ({
  id: `${revision}-${attempt}`,
  step_no: revision * 100 + 3,
  attempt_no: attempt,
  kind: 'calculation',
  status: 'succeeded',
  error_code: null,
  error_message: null,
  output_payload: output,
  started_at: null,
  finished_at: null,
})
const task = (steps: Step[]): Task => ({
  id: 'task',
  question: '统计金额',
  status: 'awaiting_input',
  phase: 'clarification',
  plan_revision: 4,
  approved_revision: 4,
  dataset_id: 'd',
  dataset_version_id: 'v',
  related_inputs: [],
  knowledge_version_ids: [],
  created_at: '2026-12-14T00:00:00Z',
  result: null,
  error_code: null,
  plan,
  steps,
})
it('只采用当前修订最近成功attempt，保留程序的精确合计与0', () => {
  const output = taskCalculation(
    task([step(4, 1, { ...describeCalculation, sample_count: 99 }), step(4, 2)]),
  )
  expect(output).toEqual({ ...describeCalculation, operation: 'describe' })
  expect(describeCalculation.columns.金额.sum).toBe('0.00')
})
it('无实际结果、结构缺项、旧修订以及未完成计算不展示', () => {
  for (const steps of [
    [],
    [step(3)],
    [{ ...step(), status: 'failed' }],
    [{ ...step(), output_payload: { sample_count: 2, columns: { 金额: { sum: '0' } } } }],
  ])
    expect(taskCalculation(task(steps))).toBeNull()
})
it('保留程序Decimal科学计数原文，拒绝非有限合计', () => {
  const output = (sum: string) => ({ ...describeCalculation, columns: { 金额: { ...describeCalculation.columns.金额, sum } } })
  expect(taskCalculation(task([step(4, 1, output('1E+150'))]))).not.toBeNull()
  expect(taskCalculation(task([step(4, 1, output('NaN'))]))).toBeNull()
})
it('仅未确认结论的分析状态可展示，不能将已成功或销售任务冒充通用计算', () => {
  expect(taskCalculation({ ...task([step()]), status: 'succeeded' })).toBeNull()
  expect(taskCalculation({ ...task([step()]), plan: null })).toBeNull()
  expect(taskCalculation({ ...task([step()]), status: 'failed' })).not.toBeNull()
})
it('历史描述统计未提供合计时不补造，完整结构仍可查看', () => {
  const column = { ...describeCalculation.columns.金额 }
  delete (column as { sum?: string }).sum
  const output = taskCalculation(
    task([
      step(4, 1, {
        ...describeCalculation,
        columns: { 金额: column },
      } as typeof describeCalculation),
    ]),
  )
  expect(output?.operation).toBe('describe')
  const columns = output?.operation === 'describe' ? output.columns : null
  expect(columns?.金额?.sum).toBeUndefined()
})
