import { expect, it } from 'vitest'
import type { Task, Step } from './api'
import { safeFailureMessage, taskFailure } from './taskFailure'
const task = (code: string, steps: Partial<Step>[] = []): Task =>
  ({ status: 'failed', error_code: code, steps: steps as Step[] }) as Task
it('通用内部错误不给伪造根因，未知错误也用人话', () => {
  expect(taskFailure(task('task_failed'))?.summary).toContain('内部错误')
  expect(taskFailure(task('new_unknown'))?.summary).toContain('无法确定具体原因')
  expect(taskFailure(task('model_timeout'))?.summary).toContain('响应超时')
})
it('选择最近失败步骤而非旧失败，优先安全错误文本，不修改原数组', () => {
  const steps = [
    {
      step_no: 1,
      attempt_no: 1,
      status: 'failed',
      error_message: '旧失败',
      finished_at: '2026-01-01T00:00:00Z',
    },
    {
      step_no: 1,
      attempt_no: 2,
      status: 'failed',
      error_message: '退款表缺少订单号字段，请修改关联计划。',
      finished_at: '2026-01-02T00:00:00Z',
    },
    { step_no: 2, status: 'succeeded', error_message: '不可选' },
  ]
  expect(taskFailure(task('task_failed', steps))?.summary).toBe(
    '退款表缺少订单号字段，请修改关联计划。',
  )
  expect(steps[0]?.error_message).toBe('旧失败')
})
it.each([
  'Traceback File internal.py',
  'https://provider.example?key=private',
  'postgresql://user:pass@db',
  'Bearer abcdef',
  'api_key=secret',
  'password=private',
  'C:\\private\\file',
  'sk-123456789abcdef',
])('不将疑似凭据堆栈地址暴露为摘要 %s', (value) => {
  expect(safeFailureMessage(value)).toBeNull()
  expect(
    taskFailure(task('task_failed', [{ status: 'failed', error_message: value }]))?.summary,
  ).toContain('内部错误')
})
it('只处理失败状态，纯文本限长且不采用HTML渲染', () => {
  expect(taskFailure({ status: 'running', error_code: 'task_failed' } as Task)).toBeNull()
  expect(safeFailureMessage(' a\n b ')).toBe('a b')
  expect(safeFailureMessage('字'.repeat(500))?.length).toBe(280)
})

it('报告生成失败只描述发布阶段未完成，不声称已查明根因', () => {
  expect(taskFailure(task('report_publish_failed'))?.summary).toBe(
    '报告生成失败，已保留完成的分析步骤。',
  )
})
