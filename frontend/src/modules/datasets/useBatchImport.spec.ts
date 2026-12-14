import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { ApiError } from '@/shared/errors'
import { createDataset, uploadVersion, getVersion } from './api'
import { useBatchImport } from './useBatchImport'
vi.mock('./api', () => ({
  createDataset: vi.fn<typeof createDataset>(),
  uploadVersion: vi.fn<typeof uploadVersion>(),
  getVersion: vi.fn<typeof getVersion>(),
}))
let wrapper: VueWrapper, state: ReturnType<typeof useBatchImport>
const changed = vi.fn<() => void>()
const file = (name = '订单.csv') => new File(['id,amount\n1,10'], name, { type: 'text/csv' })
beforeEach(() => {
  vi.resetAllMocks()
  wrapper = mount(
    defineComponent({
      setup() {
        state = useBatchImport(changed)
        return () => h('div')
      },
    }),
  )
})
afterEach(() => wrapper.unmount())
it('多个文件独立创建数据集和版本，不合并，已完成项不重复上传', async () => {
  vi.mocked(createDataset)
    .mockResolvedValueOnce({ id: 'one', name: '订单', created_at: '' })
    .mockResolvedValueOnce({ id: 'two', name: '退款', created_at: '' })
  vi.mocked(uploadVersion).mockResolvedValue({ id: 'version' } as Awaited<
    ReturnType<typeof uploadVersion>
  >)
  state.choose([file(), file('退款.csv')])
  await state.start()
  expect(createDataset).toHaveBeenCalledTimes(2)
  expect(uploadVersion).toHaveBeenNthCalledWith(
    1,
    'one',
    expect.any(File),
    expect.any(AbortSignal),
    expect.any(Function),
  )
  expect(uploadVersion).toHaveBeenNthCalledWith(
    2,
    'two',
    expect.any(File),
    expect.any(AbortSignal),
    expect.any(Function),
  )
  expect(state.items.value.map((i) => i.status)).toEqual(['uploaded', 'uploaded'])
  await state.start()
  expect(createDataset).toHaveBeenCalledTimes(2)
  expect(uploadVersion).toHaveBeenCalledTimes(2)
})
it('创建成功后上传明确4xx拒绝，重试复用数据集且不重复创建', async () => {
  vi.mocked(createDataset).mockResolvedValue({ id: 'one', name: '订单', created_at: '' })
  vi.mocked(uploadVersion)
    .mockRejectedValueOnce(new ApiError(429, 'busy', '稍后重试'))
    .mockResolvedValueOnce({ id: 'version' } as Awaited<ReturnType<typeof uploadVersion>>)
  state.choose([file()])
  await state.start()
  expect(state.items.value[0]?.status).toBe('failed')
  await state.start()
  expect(createDataset).toHaveBeenCalledTimes(1)
  expect(uploadVersion).toHaveBeenCalledTimes(2)
  expect(state.items.value[0]?.datasetId).toBe('one')
})
it.each(['create', 'upload'])('%s结果不确定不能自动重试', async (stage) => {
  vi.mocked(createDataset).mockResolvedValue({ id: 'one', name: '订单', created_at: '' })
  if (stage === 'create')
    vi.mocked(createDataset).mockRejectedValue(new ApiError(null, 'network_error', '连接中断'))
  else vi.mocked(uploadVersion).mockRejectedValue(new ApiError(503, 'service_error', '服务异常'))
  state.choose([file()])
  await state.start()
  expect(state.items.value[0]?.status).toBe('uncertain')
  const count = vi.mocked(createDataset).mock.calls.length
  await state.start()
  expect(createDataset).toHaveBeenCalledTimes(count)
  expect(uploadVersion).toHaveBeenCalledTimes(stage === 'upload' ? 1 : 0)
})
it('卸载发生在创建完成前，不继续上传或处理下一个文件', async () => {
  let finish!: (value: Awaited<ReturnType<typeof createDataset>>) => void
  vi.mocked(createDataset).mockReturnValue(new Promise((resolve) => (finish = resolve)))
  state.choose([file(), file('退款.csv')])
  const run = state.start()
  wrapper.unmount()
  finish({ id: 'one', name: '订单', created_at: '' })
  await run
  expect(uploadVersion).not.toHaveBeenCalled()
  expect(createDataset).toHaveBeenCalledTimes(1)
})
it('验证格式数量及空文件，不将无效文件送后端', async () => {
  state.choose(Array.from({ length: 11 }, () => file()))
  expect(state.error.value).toContain('最多')
  state.choose([new File([], '空.csv'), file('文本.txt')])
  expect(state.items.value.every((i) => i.status === 'invalid')).toBe(true)
  await state.start()
  expect(createDataset).not.toHaveBeenCalled()
})

it('上传不当成已解析，只有刷新真实ready响应后才可提供提问版本', async () => {
  vi.mocked(createDataset).mockResolvedValue({ id: 'one', name: '订单', created_at: '' })
  vi.mocked(uploadVersion).mockResolvedValue({ id: 'version', status: 'uploaded' } as Awaited<
    ReturnType<typeof uploadVersion>
  >)
  state.choose([file()])
  await state.start()
  expect(state.items.value[0]?.versionStatus).toBe('uploaded')
  vi.mocked(getVersion).mockResolvedValue({
    id: 'version',
    status: 'ready',
    error_message: null,
  } as Awaited<ReturnType<typeof getVersion>>)
  await state.refreshVersions()
  expect(getVersion).toHaveBeenCalledWith('one', 'version')
  expect(state.items.value[0]?.versionStatus).toBe('ready')
  expect(createDataset).toHaveBeenCalledTimes(1)
})
