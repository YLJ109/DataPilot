import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import DatasetsView from './DatasetsView.vue'
import { listDatasets } from './api'

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return { ...original, listDatasets: vi.fn<typeof listDatasets>() }
})
vi.mock('./DatasetDetail.vue', () => ({
  default: { props: ['dataset'], template: '<section>版本详情</section>' },
}))
const dataset = {
  id: 'test',
  name: '销售数据',
  created_at: '2026-12-08T00:00:00Z',
  version_count: 1,
  latest_status: 'ready' as const,
}
const wrappers: ReturnType<typeof mount>[] = []
async function page() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/datasets', component: DatasetsView }],
  })
  await router.push('/datasets')
  const wrapper = mount(DatasetsView, { global: { plugins: [createPinia(), router] } })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}
beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(listDatasets).mockResolvedValue({ items: [dataset], total: 1, page: 1, page_size: 20 })
})
afterEach(() => wrappers.splice(0).forEach((wrapper) => wrapper.unmount()))
describe('数据集列表', () => {
  it('展示接口返回的数据，不生成模拟列表', async () => {
    const wrapper = await page()
    expect(wrapper.text()).toContain('销售数据')
    expect(wrapper.text()).toContain('可预览')
  })
  it('搜索和状态筛选发送到服务器', async () => {
    const wrapper = await page()
    await wrapper.get('input[aria-label="搜索数据集名称"]').setValue('华东')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(listDatasets).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: '华东', page: 1 }),
      expect.any(AbortSignal),
    )
    await wrapper.get('[aria-label="筛选解析状态"]').setValue('failed')
    await flushPromises()
    expect(listDatasets).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: 'failed', page: 1 }),
      expect.any(AbortSignal),
    )
  })
  it('较早的响应不能覆盖新筛选结果', async () => {
    const wrapper = await page()
    let resolveOld!: (value: Awaited<ReturnType<typeof listDatasets>>) => void
    vi.mocked(listDatasets).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveOld = resolve
        }),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    vi.mocked(listDatasets).mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 20 })
    await wrapper.get('[aria-label="筛选解析状态"]').setValue('failed')
    await flushPromises()
    resolveOld({ items: [dataset], total: 1, page: 1, page_size: 20 })
    await flushPromises()
    expect(wrapper.text()).toContain('没有匹配的数据集')
    expect(wrapper.text()).not.toContain('销售数据')
  })
})
