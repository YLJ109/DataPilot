import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createRouter, createMemoryHistory, RouterLink } from 'vue-router'
import { NButton, NInput } from 'naive-ui'
import DataUploadButton from './DataUploadButton.vue'
import DatasetBatchDialog from './DatasetBatchDialog.vue'
import { createDataset, uploadVersion, getVersion } from './api'
vi.mock('./api', () => ({
  createDataset: vi.fn<typeof createDataset>(),
  uploadVersion: vi.fn<typeof uploadVersion>(),
  getVersion: vi.fn<typeof getVersion>(),
}))
let wrapper: VueWrapper
beforeEach(async () => {
  vi.resetAllMocks()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/datasets', component: { template: '<div />' } },
      { path: '/analysis', component: { template: '<div />' } },
    ],
  })
  await router.push('/datasets')
  wrapper = mount(DataUploadButton, { global: { plugins: [router] } })
})
afterEach(() => {
  wrapper.unmount()
  vi.useRealTimers()
})
async function choose() {
  const input = wrapper.get('input[aria-label="上传数据文件"]')
  Object.defineProperty(input.element, 'files', {
    configurable: true,
    value: [new File(['id,amount\n1,10'], '销售.csv')],
  })
  await input.trigger('change')
  await flushPromises()
}
it('常用入口直接打开选择器，选文件默认名称且保留未完成导入', async () => {
  const input = wrapper.get('input[aria-label="上传数据文件"]')
  const picker = vi.spyOn(input.element as HTMLInputElement, 'click')
  await wrapper.findComponent(NButton).trigger('click')
  expect(picker).toHaveBeenCalledTimes(1)
  await choose()
  const dialog = wrapper.findComponent(DatasetBatchDialog)
  expect(dialog.props('show')).toBe(true)
  expect(dialog.findAllComponents(NInput)[0]!.props('value')).toBe('销售')
  await wrapper.findComponent(NButton).trigger('click')
  expect(picker).toHaveBeenCalledTimes(1)
  expect(createDataset).not.toHaveBeenCalled()
})
it('上传后未ready不显示提问链接，刷新真实状态后附带固定版本', async () => {
  vi.mocked(createDataset).mockResolvedValue({ id: 'dataset', name: '销售', created_at: '' })
  vi.mocked(uploadVersion).mockResolvedValue({ id: 'version', status: 'uploaded' } as Awaited<
    ReturnType<typeof uploadVersion>
  >)
  await choose()
  const dialog = wrapper.findComponent(DatasetBatchDialog)
  await dialog
    .findAllComponents(NButton)
    .find((b) => b.text() === '开始上传')!
    .trigger('click')
  await flushPromises()
  expect(dialog.findComponent(RouterLink).exists()).toBe(false)
  vi.mocked(getVersion).mockResolvedValue({
    id: 'version',
    status: 'ready',
    error_message: null,
  } as Awaited<ReturnType<typeof getVersion>>)
  await dialog
    .findAllComponents(NButton)
    .find((b) => b.text() === '刷新解析状态')!
    .trigger('click')
  await flushPromises()
  expect(dialog.findComponent(RouterLink).props('to')).toEqual({
    path: '/analysis',
    query: { dataset: 'dataset', version: 'version', name: '销售' },
  })
})
it('上传弹窗自动检查解析状态，就绪后可直接提问并停止检查', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  vi.mocked(createDataset).mockResolvedValue({ id: 'dataset', name: '销售', created_at: '' })
  vi.mocked(uploadVersion).mockResolvedValue({ id: 'version', status: 'uploaded' } as Awaited<
    ReturnType<typeof uploadVersion>
  >)
  vi.mocked(getVersion).mockResolvedValue({
    id: 'version',
    status: 'ready',
    error_message: null,
  } as Awaited<ReturnType<typeof getVersion>>)
  await choose()
  const dialog = wrapper.findComponent(DatasetBatchDialog)
  await dialog
    .findAllComponents(NButton)
    .find((b) => b.text() === '开始上传')!
    .trigger('click')
  await flushPromises()
  await vi.advanceTimersByTimeAsync(3000)
  await flushPromises()
  expect(dialog.findComponent(RouterLink).exists()).toBe(true)
  expect(getVersion).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(6000)
  expect(getVersion).toHaveBeenCalledTimes(1)
})
