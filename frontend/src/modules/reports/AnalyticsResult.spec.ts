import { mount } from '@vue/test-utils'
import { describe, it, expect } from 'vitest'
import AnalyticsResult from './AnalyticsResult.vue'
import TrendChart from './TrendChart.vue'
describe('通用计算结果展示', () => {
  it('合计保持十进制原文，去重数量与均值分母分开，旧报告不补造合计', () => {
    const stats = { row_count: 3, numeric_count: 2, excluded: { missing: 1, non_numeric: 0, non_finite: 0 },
      min: 1, max: 2, mean: 1.5, median: 1.5, std: null, q1: 1, q2: 1.5, q3: 2 }
    const w = mount(AnalyticsResult, { props: { result: {
      operation: 'describe', sample_count: 3, limitations: [], columns: {
        '精确金额': { ...stats, non_empty_count: 2, distinct_count: 2, sum: '9007199254740993.10' },
        '历史字段': stats,
      },
    } } })
    expect(w.text()).toContain('9007199254740993.10')
    expect(w.text()).toContain('历史结果未提供')
    expect(w.text()).toContain('均值以有效数字数量为分母')
    expect(w.text()).toContain('不自动等同业务订单数')
    w.unmount()
  })
  it('异常候选保留真实源行号与零值，不称确认错误', () => {
    const w = mount(AnalyticsResult, {
      props: {
        result: {
          operation: 'anomalies',
          status: 'computed',
          reason: null,
          sample_count: 4,
          excluded: { missing: 1, non_numeric: 0, non_finite: 0 },
          thresholds: { q1: 1, q3: 3, iqr: 2, lower: -2, upper: 6, multiplier: 1.5 },
          total: 1,
          items: [{ row_number: 9, value: '0' }],
          limitations: [],
        },
      },
    })
    expect(w.text()).toContain('不代表已确认错误')
    expect(w.find('tbody tr').text()).toContain('9')
    expect(w.find('tbody tr').text()).toContain('0')
  })
  it('相关样本不足保留不可计算而非显示零系数', () => {
    const w = mount(AnalyticsResult, {
      props: {
        result: {
          operation: 'correlation',
          status: 'not_computable',
          reason: 'insufficient_pairs',
          sample_count: 2,
          excluded: { missing: 1, non_numeric: 0, non_finite: 0 },
          pearson_r: null,
          limitations: [],
        },
      },
    })
    expect(w.text()).toContain('有效配对样本不足')
    expect(w.text()).not.toContain('相关系数 r：0')
  })
  it('图表不把缺失值连成零，未来段标为预测', () => {
    const w = mount(TrendChart, {
      props: {
        observed: [
          { period: '1', value: '1' },
          { period: '2', value: null },
          { period: '3', value: '3' },
        ],
        forecast: [{ period: '4', value: 4 }],
      },
    })
    expect(w.findAll('path')[0]?.attributes('d')?.match(/M/g)).toHaveLength(2)
    expect(w.text()).toContain('预测值（无置信区间）')
  })
})
