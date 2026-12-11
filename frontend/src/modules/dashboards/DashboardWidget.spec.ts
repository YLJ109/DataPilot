import { expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { Report } from '@/modules/reports/api'
import DashboardWidget from './DashboardWidget.vue'

function report(content: object): Report {
  return { id: 'report-1', title: '实际报告', status: 'published', content } as Report
}
const options = { global: { stubs: { RouterLink: { template: '<a><slot /></a>' } } } }

it('摘要保留待验证假设标记，不把它显示为已确认事实', () => {
  const wrapper = mount(DashboardWidget, {
    ...options,
    props: {
      kind: 'summary',
      report: report({
        analysis: {
          claims: [{ kind: 'hypothesis', text: '渠道变化可能相关，仍需业务验证。' }],
        },
      }),
    },
  })
  expect(wrapper.text()).toContain('待验证假设')
  expect(wrapper.text()).toContain('查看报告与证据')
  wrapper.unmount()
})

it('通用统计复用真实共享结果组件，保留零值而不套用销售基期', () => {
  const wrapper = mount(DashboardWidget, {
    ...options,
    props: {
      kind: 'result',
      report: report({
        analysis_kind: 'analytics',
        plan: { operation: 'describe' },
        calculation: {
          sample_count: 3,
          columns: {
            零值字段: {
              row_count: 3,
              numeric_count: 3,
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
          limitations: ['统计并非账务核算。'],
        },
        analysis: { claims: [] },
      }),
    },
  })
  expect(wrapper.text()).toContain('零值字段')
  expect(wrapper.text()).toContain('3 / 3')
  expect(wrapper.text()).not.toContain('基期值')
  expect(wrapper.text()).not.toContain('不适用')
  wrapper.unmount()
})

it('趋势图仅使用报告真实点，null不伪装成零值', () => {
  const wrapper = mount(DashboardWidget, {
    ...options,
    props: {
      kind: 'trend',
      report: report({
        plan: {},
        calculation: {
          currency: 'CNY',
          trend: [
            { period: 'baseline', start: '2026-01-01', value: '0' },
            { period: 'comparison', start: '2026-02-01', value: null },
          ],
        },
        analysis: { claims: [] },
      }),
    },
  })
  const chart = wrapper.get('svg')
  expect(chart.attributes('aria-label')).toContain('实际值2期')
  expect(wrapper.text()).toContain('CNY')
  expect(wrapper.findAll('path')).toHaveLength(1)
  expect(wrapper.get('path').attributes('d')?.match(/M/g)).toHaveLength(1)
  expect(wrapper.get('path').attributes('d')).not.toContain('L')
  wrapper.unmount()
})
