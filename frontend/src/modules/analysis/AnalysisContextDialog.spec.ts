import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import { NSelect, NButton } from 'naive-ui'
import { listDatasets, listVersions } from '@/modules/datasets/api'
import { listDocuments } from '@/modules/knowledge/api'
import { listTasks } from './api'
import { listSources } from '@/modules/sources/api'
import AnalysisContextDialog, { type AnalysisContext } from './AnalysisContextDialog.vue'

vi.mock('@/modules/sources/api', async (load) => ({
  ...(await load<typeof import('@/modules/sources/api')>()),
  listSources: vi.fn<typeof listSources>(),
}))
vi.mock('@/modules/datasets/api', async (load) => ({
  ...(await load<typeof import('@/modules/datasets/api')>()),
  listDatasets: vi.fn<typeof listDatasets>(),
  listVersions: vi.fn<typeof listVersions>(),
}))
vi.mock('@/modules/knowledge/api', async (load) => ({
  ...(await load<typeof import('@/modules/knowledge/api')>()),
  listDocuments: vi.fn<typeof listDocuments>(),
}))
vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  listTasks: vi.fn<typeof listTasks>(),
}))

afterEach(() => vi.resetAllMocks())

it('搜索其他资料时保留已选择的知识版本和数据集', async () => {
  vi.mocked(listTasks).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(listVersions).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(listDatasets).mockImplementation(async (query) => ({
    items: [
      {
        id: query.q ? 'd2' : 'd1',
        name: query.q ? '新数据' : '已选数据',
        created_at: '',
        version_count: 1,
        latest_status: 'ready',
      },
    ],
    total: 1,
    page: 1,
    page_size: 20,
  }))
  vi.mocked(listDocuments).mockImplementation(async (_page, _signal, q) => ({
    items: [
      {
        id: q ? 'k2' : 'k1',
        title: q ? '新资料' : '已选资料',
        created_at: '',
        versions: [
          {
            id: q ? 'v2' : 'v1',
            version_no: 1,
            trust_level: 'reference',
            is_active: true,
            business_scope: null,
            source_description: null,
            dataset_id: null,
            valid_from: null,
            valid_until: null,
            chunk_count: 1,
            index_status: 'ready',
            created_at: '',
          },
        ],
      },
    ],
    total: 1,
    page: 1,
    page_size: 20,
  }))
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/analysis', component: AnalysisContextDialog }],
  })
  await router.push('/analysis')
  const wrapper = mount(AnalysisContextDialog, {
    props: { show: true },
    global: { plugins: [createPinia(), router] },
  })
  try {
    await flushPromises()
    const selects = wrapper.findAllComponents(NSelect)
    const dataset = selects.find((item) => item.props('placeholder') === '选择数据集')!
    const knowledge = selects.find(
      (item) => item.props('placeholder') === '选择已审核并索引的知识版本',
    )!
    dataset.vm.$emit('update:value', 'd1')
    knowledge.vm.$emit('update:value', ['v1'])
    await flushPromises()
    dataset.vm.$emit('search', '新数据')
    knowledge.vm.$emit('search', '新资料')
    await flushPromises()
    expect(dataset.props('options')).toEqual(
      expect.arrayContaining([
        { label: '已选数据', value: 'd1' },
        { label: '新数据', value: 'd2' },
      ]),
    )
    expect(knowledge.props('options')).toEqual(
      expect.arrayContaining([
        { label: '已选资料 · v1', value: 'v1' },
        { label: '新资料 · v1', value: 'v2' },
      ]),
    )
    expect(listDocuments).toHaveBeenLastCalledWith(1, undefined, '新资料')
  } finally {
    wrapper.unmount()
  }
})

it('只读数据库模式提交目标数据集与数据源，不夹带版本和关联输入', async () => {
  vi.mocked(listDatasets).mockResolvedValue({
    items: [{ id: 'target', name: '快照目标' }] as Awaited<
      ReturnType<typeof listDatasets>
    >['items'],
    total: 1,
    page: 1,
    page_size: 50,
  })
  vi.mocked(listDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(listSources).mockResolvedValue([{ id: 'source', name: '只读合成库' }] as Awaited<
    ReturnType<typeof listSources>
  >)
  const wrapper = mount(AnalysisContextDialog, { props: { show: true } })
  await flushPromises()
  wrapper.findAllComponents(NSelect)[0]!.vm.$emit('update:value', 'source')
  await flushPromises()
  const selects = wrapper.findAllComponents(NSelect)
  selects[1]!.vm.$emit('update:value', 'source')
  selects[2]!.vm.$emit('update:value', 'target')
  await flushPromises()
  expect(wrapper.text()).not.toContain('选择已解析版本')
  const button = wrapper.findAllComponents(NButton).find((b) => b.text() === '使用所选资料')!
  await button.trigger('click')
  const value = wrapper.emitted('confirm')?.[0]?.[0] as AnalysisContext
  expect(value.source_id).toBe('source')
  expect(value.dataset_id).toBe('target')
  expect(value.dataset_version_id).toBeUndefined()
  expect(value.related_inputs).toEqual([])
  wrapper.unmount()
})
