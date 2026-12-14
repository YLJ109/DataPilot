import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { NCheckbox, NInputNumber, NSelect } from 'naive-ui'
import WorkflowsView from './WorkflowsView.vue'
import { listWorkflows } from './api'
import { listReports } from '@/modules/reports/api'

vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  listWorkflows: vi.fn<typeof listWorkflows>(),
}))
vi.mock('@/modules/reports/api', async (load) => ({
  ...(await load<typeof import('@/modules/reports/api')>()),
  listReports: vi.fn<typeof listReports>(),
}))
let wrapper: VueWrapper

afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})

it('频率预设与自定义可切换，运行限制默认折叠且授权不随频率变化', async () => {
  vi.mocked(listWorkflows).mockResolvedValue([])
  vi.mocked(listReports).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/workflows', component: WorkflowsView }],
  })
  await router.push('/workflows')
  wrapper = mount(WorkflowsView, {
    global: {
      plugins: [router],
      stubs: {
        WorkspaceLayout: { template: '<div><slot name="actions"/><slot/></div>' },
        AppModal: {
          props: ['show'],
          template: '<div v-if="show"><slot/><slot name="footer"/></div>',
        },
      },
    },
  })
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === '新建工作流')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.get('details.workflow-advanced').attributes('open')).toBeUndefined()
  expect(wrapper.get('details.workflow-advanced summary').text()).toContain('最多 10 次')
  const frequency = wrapper
    .findAllComponents(NSelect)
    .find((select) =>
      (select.props('options') as { value: string }[]).some((option) => option.value === 'custom'),
    )!
  expect(frequency.props('value')).toBe('60')
  const authorization = () =>
    wrapper.findAllComponents(NCheckbox).find((box) => box.text().includes('我同意'))!
  expect(authorization().props('checked')).toBe(false)
  frequency.vm.$emit('update:value', '1440')
  await flushPromises()
  expect(frequency.props('value')).toBe('1440')
  frequency.vm.$emit('update:value', 'custom')
  await flushPromises()
  const minutes = wrapper
    .findAllComponents(NInputNumber)
    .find((input) => input.props('max') === 43200)!
  expect(minutes.props('value')).toBe(1440)
  minutes.vm.$emit('update:value', 90)
  await flushPromises()
  expect(minutes.props('value')).toBe(90)
  expect(frequency.props('value')).toBe('custom')
  expect(authorization().props('checked')).toBe(false)
  expect(wrapper.text()).toContain('保存为暂停')
})
