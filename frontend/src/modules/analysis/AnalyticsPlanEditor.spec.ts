import { mount, flushPromises } from '@vue/test-utils'
import { it, expect } from 'vitest'
import { NSelect, NButton } from 'naive-ui'
import AnalyticsPlanEditor from './AnalyticsPlanEditor.vue'
import type { AnalyticsPlan } from './api'
it('通用方法只编辑真实参数，保存独立草稿并保留限制', async () => {
  const plan: AnalyticsPlan = {
    analysis_kind: 'analytics',
    operation: 'correlation',
    parameters: { x_column: '数量', y_column: '金额' },
    evidence_ids: ['e1'],
    limitations: ['相关不代表因果'],
  }
  const w = mount(AnalyticsPlanEditor, {
    props: { plan, columns: ['数量', '金额', '折扣'], busy: false },
  })
  expect(w.text()).not.toContain('基期')
  w.findAllComponents(NSelect)[1]!.vm.$emit('update:value', '折扣')
  await flushPromises()
  expect(plan.parameters.y_column).toBe('金额')
  expect(w.emitted('dirty')?.at(-1)).toEqual([true])
  await w.getComponent(NButton).trigger('click')
  const saved = w.emitted('save')?.[0]?.[0] as AnalyticsPlan
  expect(saved.parameters.y_column).toBe('折扣')
  expect(saved.evidence_ids).toEqual(['e1'])
  expect(saved.limitations).toEqual(['相关不代表因果'])
  w.unmount()
})
