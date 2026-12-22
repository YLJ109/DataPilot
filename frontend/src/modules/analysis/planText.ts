import type { Plan } from './api'

export function planText(plan: Plan): string {
  if (plan.analysis_kind === 'source_query') return plan.definition
  if (plan.analysis_kind === 'analytics') {
    const p = plan.parameters
    switch (plan.operation) {
      case 'group_sum':
        return `按${p.group_column}分组，汇总${p.value_column}，按合计${p.order === 'asc' ? '升序' : '降序'}排列。`
      case 'describe':
        return `汇总${p.columns?.length ? p.columns.join('、') : '全部适用字段'}的数量、缺失和分布情况。`
      case 'correlation':
        return `分析${p.x_column}与${p.y_column}的相关程度，不据此判断因果。`
      case 'anomalies':
        return `找出${p.column}中偏离通常范围的记录，供你核查。`
      case 'forecast':
        return `根据${p.date_column}和${p.value_column}，预测未来${p.horizon}个${({ day: '日', week: '周', month: '月' } as Record<string, string>)[p.frequency || ''] || '期间'}的趋势。`
    }
  }
  return `对比${plan.baseline.start}至${plan.baseline.end}与${plan.comparison.start}至${plan.comparison.end}的${plan.metric}${plan.dimension_columns?.length || plan.dimension_column ? `，按${plan.dimension_columns?.join('、') || plan.dimension_column}查看差异` : ''}。`
}
