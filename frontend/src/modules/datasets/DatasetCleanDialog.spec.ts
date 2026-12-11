import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { NButton, NSelect } from 'naive-ui'
import DatasetCleanDialog from './DatasetCleanDialog.vue'
import { applyCleaning, previewCleaning, type CleaningPreview, type VersionDetail } from './api'

vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  applyCleaning: vi.fn<typeof applyCleaning>(),
  previewCleaning: vi.fn<typeof previewCleaning>(),
}))
const version = {
  id: 'version-1',
  dataset_id: 'dataset-1',
  version_no: 1,
  status: 'ready',
  created_at: '2026-12-11T00:00:00Z',
  error_message: null,
  profile: {
    row_count: 2,
    columns: ['名称', '金额'],
    missing_count: {},
    preview: [
      { 名称: '甲', 金额: '0' },
      { 名称: '甲', 金额: '0' },
    ],
  },
} satisfies VersionDetail
const preview: CleaningPreview = {
  preview_token: 'confirmed-source-and-operations',
  input_rows: 2,
  output_rows: 1,
  changed_cells: 0,
  removed_rows: 1,
  columns: ['名称', '金额'],
  preview: [{ 名称: '甲', 金额: '0' }],
  operation_counts: [{ kind: 'deduplicate', affected: 1 }],
}
let wrapper: VueWrapper
beforeEach(() => {
  vi.mocked(previewCleaning).mockResolvedValue(preview)
  vi.mocked(applyCleaning).mockResolvedValue({ ...version, id: 'version-2', version_no: 2 })
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
async function page() {
  wrapper = mount(DatasetCleanDialog, {
    props: { datasetId: 'dataset-1', version },
    global: { stubs: { teleport: true } },
  })
  wrapper.findAllComponents(NSelect)[0]!.vm.$emit('update:value', 'deduplicate')
  await flushPromises()
}
function button(text: string) {
  return wrapper.findAllComponents(NButton).find((item) => item.text() === text)!
}
it('预览不创建版本，明确确认后提交预览token，网络重试复用幂等键', async () => {
  await page()
  expect(button('创建新版本').props('disabled')).toBe(true)
  await button('预览清洗结果').trigger('click')
  await flushPromises()
  expect(applyCleaning).not.toHaveBeenCalled()
  expect(previewCleaning).toHaveBeenCalledWith(
    'dataset-1',
    'version-1',
    [{ kind: 'deduplicate', subset: null }],
    expect.any(AbortSignal),
  )
  expect(wrapper.text()).toContain('2 → 1 行')
  vi.mocked(applyCleaning).mockRejectedValueOnce(new Error('连接中断，请重试'))
  await button('创建新版本').trigger('click')
  await flushPromises()
  const key = vi.mocked(applyCleaning).mock.calls[0]![4]
  expect(wrapper.emitted('created')).toBeUndefined()
  await button('创建新版本').trigger('click')
  await flushPromises()
  expect(vi.mocked(applyCleaning).mock.calls[1]![4]).toBe(key)
  expect(vi.mocked(applyCleaning).mock.calls[1]![3]).toBe(preview.preview_token)
  expect(wrapper.emitted('created')?.[0]?.[0]).toMatchObject({ id: 'version-2' })
})
it('更改规则会清空旧预览，不能拿旧token创建版本', async () => {
  await page()
  await button('预览清洗结果').trigger('click')
  await flushPromises()
  wrapper.findAllComponents(NSelect)[0]!.vm.$emit('update:value', 'trim')
  await flushPromises()
  expect(wrapper.find('[aria-label="清洗预览"]').exists()).toBe(false)
  expect(button('创建新版本').props('disabled')).toBe(true)
  await button('预览清洗结果').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('请选择第 1 条规则的字段')
  expect(previewCleaning).toHaveBeenCalledOnce()
})
it('切换源版本后忽略旧的预览响应', async () => {
  let resolve!: (value: CleaningPreview) => void
  vi.mocked(previewCleaning).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done
      }),
  )
  await page()
  await button('预览清洗结果').trigger('click')
  await wrapper.setProps({ version: { ...version, id: 'other-source', version_no: 3 } })
  resolve(preview)
  await flushPromises()
  expect(wrapper.find('[aria-label="清洗预览"]').exists()).toBe(false)
  expect(button('创建新版本').props('disabled')).toBe(true)
})
