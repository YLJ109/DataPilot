import type { Step, Task } from './api'
const messages: Record<string, string> = {
  report_publish_failed: '报告生成失败，已保留完成的分析步骤。',
  model_timeout: '模型服务响应超时，本次分析尚未完成。',
  model_unavailable: '模型服务暂时不可用，本次分析尚未完成。',
  model_connection_error: '暂时无法连接模型服务，本次分析尚未完成。',
  validation_failed: '分析结果未通过独立核算，报告尚未发布。',
  claim_validation_failed: '分析结论未通过引用校验，报告尚未发布。',
  verification_failed: '分析结果未通过复核，报告尚未发布。',
  invalid_columns: '分析计划中的字段与当前数据不匹配。',
  budget_exceeded: '本次分析已达到授权费用或调用上限。',
  task_failed: '分析处理出现内部错误，本次分析未能完成。',
}
export function safeFailureMessage(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const text = value.trim()
  if (
    !text ||
    /traceback|https?:\/\/|postgres(?:ql)?[:+]|bearer\s|api[_ -]?key|password|secret|sk-[a-z0-9]{8}|[A-Z]:[\\/]|(?:token|密钥)\s*[:=]/i.test(
      text,
    )
  )
    return null
  return text.replace(/\s+/g, ' ').slice(0, 280)
}
function newestStep(a: Step, b: Step) {
  const at = Date.parse(a.finished_at || a.started_at || ''),
    bt = Date.parse(b.finished_at || b.started_at || '')
  return Number.isFinite(at) && Number.isFinite(bt) && at !== bt
    ? bt - at
    : b.step_no - a.step_no || b.attempt_no - a.attempt_no
}
function verificationIssues(task: Task): string[] {
  if (task.error_code !== 'verification_failed' || !Number.isInteger(task.plan_revision)) return []
  const latest = (task.steps || [])
    .filter(
      (step) =>
        step.kind === 'verification' && Math.floor(step.step_no / 100) === task.plan_revision,
    )
    .slice()
    .sort(newestStep)[0]
  const data = latest?.output_payload?.data
  if (latest?.status !== 'succeeded' || !data || typeof data !== 'object' || Array.isArray(data))
    return []
  const review = data as Record<string, unknown>
  if (!['failed', 'unknown'].includes(String(review.status)) || !Array.isArray(review.issues))
    return []
  return [
    ...new Set(
      review.issues.flatMap((issue: unknown) => {
        if (!issue || typeof issue !== 'object' || Array.isArray(issue)) return []
        const message = safeFailureMessage((issue as Record<string, unknown>).message)
        return message ? [message] : []
      }),
    ),
  ].slice(0, 3)
}
export function taskFailure(task: Task | null) {
  if (!task || task.status !== 'failed') return null
  const latest = (task.steps || [])
    .filter((s) => s.status === 'failed')
    .slice()
    .sort(newestStep)[0]
  const code = latest?.error_code || task.error_code
  return {
    summary:
      safeFailureMessage(latest?.error_message) ||
      messages[code || ''] ||
      '分析未能完成，目前无法确定具体原因。',
    guidance: '已完成的步骤仍保留，可查看失败详情了解处理进度。',
    code: code || null,
    issues: verificationIssues(task),
  }
}
