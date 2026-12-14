import { expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import TaskRunDetails from './TaskRunDetails.vue'
import type { Task } from '@/modules/analysis/api'

it('仅折叠技术用量，失败状态、执行步骤及未知费用仍可见', () => {
  const wrapper = mount(TaskRunDetails, {
    props: {
      task: {
        id: 'task',
        status: 'failed',
        phase: 'execution',
        plan_revision: 2,
        usage: {
          model_calls: 3,
          input_tokens: 400,
          output_tokens: 80,
          complete: false,
          cost_cents: null,
        },
        steps: [{ id: 'step', step_no: 1, attempt_no: 1, kind: 'analysis', status: 'failed' }],
      } as unknown as Task,
    },
    global: { stubs: { AppModal: true } },
  })
  const technical = wrapper.get('details.run-diagnostics')
  expect(technical.attributes('open')).toBeUndefined()
  expect(technical.text()).toContain('400 / 80 token')
  expect(wrapper.get('.resource-summary').text()).toContain('失败')
  expect(wrapper.findAll('dl')[0]!.text()).toContain('部分用量缺失')
  expect(wrapper.get('table').text()).toContain('失败')
  expect(wrapper.get('table').element.closest('details')).toBeNull()
  wrapper.unmount()
})
