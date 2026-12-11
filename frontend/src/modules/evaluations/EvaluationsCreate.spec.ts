import { afterEach, beforeEach, it, expect, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createRouter, createMemoryHistory } from 'vue-router'
import { createPinia } from 'pinia'
import { NButton, NSelect, NInput } from 'naive-ui'
import EvaluationsView from './EvaluationsView.vue'
import { listSuites, createSuite } from './api'
import { getTask, listTasks, type Task } from '@/modules/analysis/api'
vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  listSuites: vi.fn<typeof listSuites>(),
  createSuite: vi.fn<typeof createSuite>(),
}))
vi.mock('@/modules/analysis/api', async (load) => ({
  ...(await load<typeof import('@/modules/analysis/api')>()),
  getTask: vi.fn<typeof getTask>(),
  listTasks: vi.fn<typeof listTasks>(),
}))
let wrapper: VueWrapper
const task = {
  id: 'task',
  question: '合成金额描述',
  dataset_id: 'dataset',
  dataset_version_id: 'version',
  knowledge_version_ids: [],
  related_inputs: [],
  plan: {
    analysis_kind: 'analytics',
    operation: 'describe',
    parameters: { columns: ['金额'] },
    evidence_ids: [],
    limitations: [],
  },
} as unknown as Task
beforeEach(() => {
  vi.mocked(listSuites).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(listTasks).mockResolvedValue({ items: [task], total: 1, page: 1, page_size: 20 })
  vi.mocked(getTask).mockResolvedValue(task)
  vi.mocked(createSuite).mockResolvedValue({
    id: 'suite',
    name: '通用',
    job_count: 2,
    case_count: 1,
    created_at: '2026-12-11T00:00:00Z',
  })
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
async function open() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/evaluations/:id?', component: EvaluationsView }],
  })
  await router.push('/evaluations')
  wrapper = mount(EvaluationsView, { global: { plugins: [router, createPinia()] } })
  await flushPromises()
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '新建题集')!
    .trigger('click')
  await flushPromises()
}
it('手动加入通用题集提交字段标准答案而不要求销售基期', async () => {
  await open()
  wrapper.getComponent(NSelect).vm.$emit('update:value', 'task')
  await flushPromises()
  expect(
    wrapper.findAllComponents(NInput).some((c) => c.props('placeholder') === '数字或不适用'),
  ).toBe(false)
  const answer = wrapper
    .findAllComponents(NInput)
    .find((c) => c.props('inputProps')?.['aria-label'] === '通用分析标准结果')!
  answer.vm.$emit('update:value', '{"/columns/金额/mean":"10.5","passed":true}')
  await flushPromises()
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text().startsWith('加入题集'))!
    .trigger('click')
  await flushPromises()
  const name = wrapper.findAllComponents(NInput).find((c) => c.props('maxlength') === '120')!
  name.vm.$emit('update:value', '通用题集')
  await flushPromises()
  await wrapper
    .findAllComponents(NButton)
    .find((b) => b.text() === '保存题集')!
    .trigger('click')
  await flushPromises()
  expect(createSuite).toHaveBeenCalledWith('通用题集', [
    expect.objectContaining({
      plan: task.plan,
      expected_baseline: null,
      expected_comparison: null,
      related_inputs: [],
      expected_results: { '/columns/金额/mean': '10.5', passed: true },
    }),
  ])
})
it('导入非法通用题集显示可修正原因，不提交或丢失字段', async () => {
  await open()
  const input = globalThis.document.querySelector<HTMLInputElement>('input[type="file"]')!
  Object.defineProperty(input, 'files', {
    configurable: true,
    value: [
      {
        size: 100,
        text: async () =>
          JSON.stringify({
            name: '无答案',
            cases: [
              {
                question: '描述',
                dataset_id: 'd',
                dataset_version_id: 'v',
                plan: { analysis_kind: 'analytics', operation: 'describe', parameters: {} },
              },
            ],
          }),
      },
    ],
  })
  input.dispatchEvent(new Event('change', { bubbles: true }))
  await flushPromises()
  expect(globalThis.document.body.textContent).toContain('至少一项标准结果或预期拒绝代码')
  expect(createSuite).not.toHaveBeenCalled()
  Object.defineProperty(input, 'files', {
    configurable: true,
    value: [
      {
        size: 100,
        text: async () =>
          JSON.stringify({
            name: '已修正通用题集',
            cases: [
              {
                question: task.question,
                dataset_id: task.dataset_id,
                dataset_version_id: task.dataset_version_id,
                plan: task.plan,
                expected_results: { sample_count: 3 },
              },
            ],
          }),
      },
    ],
  })
  input.dispatchEvent(new Event('change', { bubbles: true }))
  await flushPromises()
  expect(globalThis.document.body.textContent).not.toContain('至少一项标准结果或预期拒绝代码')
  expect(
    wrapper
      .findAllComponents(NInput)
      .find((c) => c.props('maxlength') === '120')
      ?.props('value'),
  ).toBe('已修正通用题集')
  expect(createSuite).not.toHaveBeenCalled()
})

it('导入按钮使用原生可聚焦按钮打开隐藏文件选择', async () => {
  await open()
  const input = globalThis.document.querySelector<HTMLInputElement>('input[type="file"]')!
  expect(input.hidden).toBe(true)
  const choose = wrapper.findAllComponents(NButton).find((b) => b.text() === '选择 JSON 题集')!
  expect(choose.element.tagName).toBe('BUTTON')
  const click = vi.spyOn(input, 'click').mockImplementation(() => {})
  await choose.trigger('click')
  expect(click).toHaveBeenCalledTimes(1)
  click.mockRestore()
})
