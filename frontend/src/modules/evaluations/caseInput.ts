import type { EvaluationCase } from './api'
export function expectedResults(value: unknown): NonNullable<EvaluationCase['expected_results']> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new Error('标准结果须为 JSON 对象，字段路径对应标准值')
  const entries = Object.entries(value)
  if (entries.length > 100) throw new Error('标准结果最多 100 项')
  for (const [key, item] of entries) {
    if (!key.trim()) throw new Error('标准结果字段路径不能为空')
    if (
      item !== null &&
      typeof item !== 'string' &&
      typeof item !== 'boolean' &&
      (typeof item !== 'number' || !Number.isSafeInteger(item))
    )
      throw new Error('标准值只支持字符串、安全整数、布尔或 null；小数请使用十进制字符串')
  }
  return value as NonNullable<EvaluationCase['expected_results']>
}
export function parseExpectedResults(text: string) {
  try {
    return expectedResults(JSON.parse(text))
  } catch (reason) {
    if (reason instanceof SyntaxError) throw new Error('标准结果 JSON 格式无效')
    throw reason
  }
}
export function parseSuiteInput(value: unknown): { name: string; cases: EvaluationCase[] } {
  if (
    !value ||
    typeof value !== 'object' ||
    !('name' in value) ||
    typeof value.name !== 'string' ||
    !value.name.trim() ||
    value.name.length > 120
  )
    throw new Error('题集名称须为 1 至 120 字符')
  if (
    !('cases' in value) ||
    !Array.isArray(value.cases) ||
    value.cases.length < 1 ||
    value.cases.length > 60
  )
    throw new Error('题集需要包含 1 至 60 题')
  for (const [index, item] of value.cases.entries()) {
    const fail = (text: string) => {
      throw new Error(`第 ${index + 1} 题：${text}`)
    }
    if (
      !item ||
      typeof item !== 'object' ||
      typeof item.question !== 'string' ||
      !item.question.trim() ||
      typeof item.dataset_id !== 'string' ||
      typeof item.dataset_version_id !== 'string' ||
      !item.plan ||
      typeof item.plan !== 'object'
    )
      fail('缺少问题、数据集、冻结版本或计划')
    if (item.plan.analysis_kind === 'source_query')
      fail('请先完成数据库查询并确认冻结快照的分析计划')
    if (item.plan.analysis_kind === 'analytics') {
      if (Array.isArray(item.related_inputs) && item.related_inputs.length)
        fail('通用分析仅使用主表，请移除关联输入并核对标准结果')
      if (!['group_sum', 'describe', 'correlation', 'anomalies', 'forecast'].includes(item.plan.operation))
        fail('不支持该通用分析方法')
      if (item.expected_baseline != null || item.expected_comparison != null)
        fail('通用分析不使用基期或对比期标准值')
      const results = expectedResults(item.expected_results ?? {})
      if (!Object.keys(results).length && !item.expected_error_code)
        fail('请提供至少一项标准结果或预期拒绝代码')
    } else if (item.plan.analysis_kind && item.plan.analysis_kind !== 'sales')
      fail('不支持该计划类型')
    else if (!('expected_baseline' in item) || !('expected_comparison' in item))
      fail('销售对比须明确提供基期与对比期标准值，可为 null')
    if (item.expected_results !== undefined) expectedResults(item.expected_results)
  }
  return value as { name: string; cases: EvaluationCase[] }
}
