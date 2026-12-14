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

function reviewStep(
  stepNo: number,
  attempt: number,
  status: string,
  messages: string[],
  finished = '2026-12-14T12:00:00Z',
): Step {
  return {
    id: `step-${stepNo}-${attempt}`,
    step_no: stepNo,
    attempt_no: attempt,
    kind: 'verification',
    status: 'succeeded',
    error_code: null,
    error_message: null,
    output_payload: { data: { status, issues: messages.map((message) => ({ message })) } },
    started_at: finished,
    finished_at: finished,
  }
}
function verificationTask(steps: Step[]): Task {
  return { ...task('verification_failed', steps), plan_revision: 4 }
}
it('只展示当前修订最新复核的公开意见，最多三项且去重', () => {
  const result = taskFailure(
    verificationTask([
      reviewStep(306, 1, 'failed', ['旧修订意见']),
      reviewStep(406, 1, 'failed', ['旧候选意见']),
      reviewStep(408, 1, 'failed', [
        '地区金额不一致',
        '缺少趋势依据',
        '地区金额不一致',
        '口径不完整',
        '第四项',
      ]),
    ]),
  )
  expect(result?.issues).toEqual(['地区金额不一致', '缺少趋势依据', '口径不完整'])
})
it('同修订重试后已经通过，不能显示以前失败意见', () => {
  const result = taskFailure(
    verificationTask([
      reviewStep(408, 1, 'failed', ['旧拒绝意见'], '2026-12-14T12:00:00Z'),
      reviewStep(406, 2, 'passed', [], '2026-12-14T13:00:00Z'),
    ]),
  )
  expect(result?.issues).toEqual([])
})
it('同一步骤新attempt通过后不回退旧拒绝意见', () => {
  expect(
    taskFailure(
      verificationTask([
        reviewStep(408, 1, 'failed', ['旧拒绝意见']),
        reviewStep(408, 2, 'passed', []),
      ]),
    )?.issues,
  ).toEqual([])
})
it('复核原因过滤凭据和堆栈，只采用message而不读取私有内容', () => {
  const step = reviewStep(408, 1, 'failed', [
    'https://private.example',
    'Traceback internal.py',
    'password=private',
    'Bearer private',
    '金额与依据不一致',
  ])
  step.output_payload!.private_chain = '秘密推理'
  expect(taskFailure(verificationTask([step]))?.issues).toEqual(['金额与依据不一致'])
})
it('缺少当前修订公开原因时保持泛化，不读取旧修订或其他错误阶段', () => {
  const old = reviewStep(308, 1, 'failed', ['旧修订意见'])
  expect(taskFailure(verificationTask([old]))?.issues).toEqual([])
  expect(
    taskFailure({
      ...verificationTask([reviewStep(408, 1, 'failed', ['复核意见'])]),
      error_code: 'report_publish_failed',
    })?.issues,
  ).toEqual([])
  const result = taskFailure(verificationTask([reviewStep(408, 1, 'failed', ['api_key=private'])]))
  expect(result?.issues).toEqual([])
  expect(result?.summary).toContain('未通过复核')
})
