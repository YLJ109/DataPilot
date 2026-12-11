import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PlanEditor from './PlanEditor.vue'
import type { SalesPlan as Plan } from './api'

const plan: Plan = {
  metric: '销售额',
  definition: '实收销售额',
  currency: 'CNY',
  date_column: '日期',
  amount_column: '金额',
  dimension_column: null,
  baseline: { start: '2026-04-01', end: '2026-06-30' },
  comparison: { start: '2026-07-01', end: '2026-09-30' },
  filters: {},
  evidence_ids: [],
  limitations: [],
}

describe('计划编辑', () => {
  it('未保存的修改不改变已确认计划，保存返回独立草稿，服务器刷新后清除脏状态', async () => {
    const wrapper = mount(PlanEditor, { props: { plan, columns: ['日期', '金额'], busy: false } })
    await wrapper.find('input').setValue('净销售额')
    expect(plan.metric).toBe('销售额')
    expect(wrapper.emitted('dirty')?.at(-1)).toEqual([true])
    await wrapper.get('form').trigger('submit')
    const saved = wrapper.emitted('save')?.[0]?.[0] as Plan
    expect(saved.metric).toBe('净销售额')
    await wrapper.setProps({ plan: JSON.parse(JSON.stringify(saved)) as Plan })
    expect(wrapper.emitted('dirty')?.at(-1)).toEqual([false])
    wrapper.unmount()
  })
})
