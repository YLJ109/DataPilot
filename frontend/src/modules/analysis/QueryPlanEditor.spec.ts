import { mount, flushPromises } from '@vue/test-utils'
import { it, expect } from 'vitest'
import { NInput, NButton } from 'naive-ui'
import QueryPlanEditor from './QueryPlanEditor.vue'
import type { SourceQueryPlan } from './api'
it('AI查询只在保存时提交修改且保留物理表范围', async () => {
  const plan: SourceQueryPlan = {
    analysis_kind: 'source_query',
    sql: 'SELECT amount FROM business.sales',
    definition: '读取合成金额',
    tables: [{ schema_name: 'business', table_name: 'sales' }],
    limitations: ['仅允许表'],
  }
  const w = mount(QueryPlanEditor, { props: { plan, busy: false } })
  w.findAllComponents(NInput)[1]!.vm.$emit(
    'update:value',
    'SELECT date, amount FROM business.sales',
  )
  await flushPromises()
  expect(plan.sql).toBe('SELECT amount FROM business.sales')
  expect(w.emitted('save')).toBeUndefined()
  await w.getComponent(NButton).trigger('click')
  const saved = w.emitted('save')?.[0]?.[0] as SourceQueryPlan
  expect(saved.tables).toEqual(plan.tables)
  expect(saved.sql).toContain('date, amount')
  w.unmount()
})
