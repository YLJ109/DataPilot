import { NSelect } from 'naive-ui'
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

it('切换关联版本清除旧匹配字段，不允许重复关联或缺字段计划提交', async () => {
  const initial: Plan = {
    ...plan,
    joins: [
      {
        version_id: 'refund',
        alias: 'refund',
        kind: 'refund',
        left_key: '订单号',
        right_key: '订单号',
        amount_column: '退款额',
      },
    ],
  }
  const wrapper = mount(PlanEditor, {
    props: {
      plan: initial,
      columns: ['日期', '金额', '订单号'],
      relatedColumns: { refund: ['订单号', '退款额'], lookup: ['产品号', '名称'] },
      busy: false,
    },
  })
  const select = wrapper
    .findAllComponents(NSelect)
    .find(
      (c) =>
        c.props('value') === 'refund' &&
        Array.isArray(c.props('options')) &&
        c.props('options').some((o: unknown) => (o as { value: string }).value === 'lookup'),
    )!
  select.vm.$emit('update:value', 'lookup')
  await wrapper.vm.$nextTick()
  await wrapper.get('form').trigger('submit')
  expect(wrapper.emitted('save')).toBeUndefined()
  expect(wrapper.text()).toContain('请选择当前主表')
  expect(initial.joins?.[0]?.right_key).toBe('订单号')
  wrapper.unmount()
})

it('后续关联可使用前序关联提供的字段，不拒绝合法链式计划', async () => {
  const chained: Plan = {
    ...plan,
    joins: [
      {
        version_id: 'products',
        alias: 'product',
        kind: 'lookup',
        left_key: '产品号',
        right_key: '产品号',
        amount_column: null,
      },
      {
        version_id: 'regions',
        alias: 'region',
        kind: 'lookup',
        left_key: 'product.区域号',
        right_key: '区域号',
        amount_column: null,
      },
    ],
  }
  const wrapper = mount(PlanEditor, {
    props: {
      plan: chained,
      columns: ['日期', '金额', '产品号'],
      relatedColumns: { products: ['产品号', '区域号'], regions: ['区域号', '区域名'] },
      busy: false,
    },
  })
  await wrapper.get('form').trigger('submit')
  expect(wrapper.emitted('save')?.[0]?.[0]).toEqual(
    expect.objectContaining({ joins: chained.joins }),
  )
  const left = wrapper
    .findAllComponents(NSelect)
    .find((s) => s.props('value') === 'product.区域号')!
  expect(left.props('options')).toContainEqual({ label: 'product.区域号', value: 'product.区域号' })
  wrapper.unmount()
})
