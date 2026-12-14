import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import { NSelect, NButton } from 'naive-ui'
import { getVersion, listDatasets, listVersions } from '@/modules/datasets/api'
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
  getVersion: vi.fn<typeof getVersion>(),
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

it('恢复旧版本时定向读取，不会被第一页最新版本替换；重开恢复新的完整选择', async () => {
  vi.mocked(listDatasets).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
  vi.mocked(listDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(listVersions).mockImplementation(async (id) => ({
    items: [
      { id: id + '-latest', dataset_id: id, version_no: 30, status: 'ready', created_at: '' },
    ],
    total: 30,
    page: 1,
    page_size: 20,
  }))
  vi.mocked(getVersion).mockImplementation(async (id, version) => ({
    id: version,
    dataset_id: id,
    version_no: 1,
    status: 'ready',
    created_at: '',
    profile: null,
    error_message: null,
  }))
  const initial: AnalysisContext = {
    dataset_id: 'main',
    dataset_version_id: 'main-old',
    knowledge_version_ids: [],
    related_inputs: [{ dataset_id: 'refund', version_id: 'refund-old' }],
    label: '旧订单',
  }
  const wrapper = mount(AnalysisContextDialog, { props: { show: true, initial } })
  await flushPromises()
  const confirm = () =>
    wrapper.findAllComponents(NButton).find((item) => item.text() === '使用所选资料')!
  await confirm().trigger('click')
  expect(wrapper.emitted('confirm')![0]![0]).toMatchObject({
    dataset_version_id: 'main-old',
    related_inputs: initial.related_inputs,
  })
  expect(getVersion).toHaveBeenCalledWith('main', 'main-old')
  expect(getVersion).toHaveBeenCalledWith('refund', 'refund-old')
  await wrapper.setProps({ show: false })
  await wrapper.setProps({
    show: true,
    initial: {
      ...initial,
      dataset_id: 'other',
      dataset_version_id: 'other-old',
      related_inputs: [],
      label: '另一份',
    },
  })
  await flushPromises()
  await confirm().trigger('click')
  expect(wrapper.emitted('confirm')!.at(-1)![0]).toMatchObject({
    dataset_id: 'other',
    dataset_version_id: 'other-old',
    related_inputs: [],
  })
  wrapper.unmount()
})

it('重新打开资料选择完整恢复数据库连接与目标数据集', async () => {
  vi.mocked(listDatasets).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
  vi.mocked(listDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(listSources).mockResolvedValue([{ id: 'source', name: '业务只读库' }] as Awaited<
    ReturnType<typeof listSources>
  >)
  const wrapper = mount(AnalysisContextDialog, {
    props: {
      show: true,
      initial: {
        dataset_id: 'target',
        source_id: 'source',
        knowledge_version_ids: [],
        related_inputs: [],
        label: '业务库',
      },
    },
  })
  await flushPromises()
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '使用所选资料')!
    .trigger('click')
  expect(wrapper.emitted('confirm')![0]![0]).toMatchObject({
    dataset_id: 'target',
    source_id: 'source',
    related_inputs: [],
  })
  expect((wrapper.emitted('confirm')![0]![0] as AnalysisContext).dataset_version_id).toBeUndefined()
  wrapper.unmount()
})

it('只选择数据集即可使用最新就绪版本，业务规则与费用默认折叠', async () => {
  vi.mocked(listDatasets).mockResolvedValue({
    items: [{ id: 'main', name: '订单', created_at: '', version_count: 3, latest_status: 'ready' }],
    total: 1,
    page: 1,
    page_size: 50,
  })
  vi.mocked(listDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(listVersions).mockResolvedValue({
    items: [
      { id: 'old', dataset_id: 'main', version_no: 1, status: 'ready', created_at: '' },
      { id: 'latest', dataset_id: 'main', version_no: 2, status: 'ready', created_at: '' },
      { id: 'processing', dataset_id: 'main', version_no: 3, status: 'processing', created_at: '' },
    ],
    total: 3,
    page: 1,
    page_size: 20,
  })
  const wrapper = mount(AnalysisContextDialog, { props: { show: true } })
  await flushPromises()
  wrapper
    .findAllComponents(NSelect)
    .find((item) => item.props('placeholder') === '选择数据集')!
    .vm.$emit('update:value', 'main')
  await flushPromises()
  const button = wrapper.findAllComponents(NButton).find((item) => item.text() === '使用所选资料')!
  expect(button.props('disabled')).toBe(false)
  expect(document.querySelector('.context-options')?.hasAttribute('open')).toBe(false)
  await button.trigger('click')
  expect((wrapper.emitted('confirm')![0]![0] as AnalysisContext).dataset_version_id).toBe('latest')
  wrapper.unmount()
})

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

it('关联表版本加载或失败期间不可提交旧版本，成功确认显示全部资料', async () => {
  vi.mocked(listDatasets).mockResolvedValue({
    items: ['main', 'refund', 'lookup'].map((id) => ({
      id,
      name: id,
      created_at: '',
      version_count: 1,
      latest_status: 'ready' as const,
    })),
    total: 3,
    page: 1,
    page_size: 50,
  })
  vi.mocked(listDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(listVersions).mockImplementation(async (id) => ({
    items: [{ id: id + '-v', dataset_id: id, version_no: 1, status: 'ready', created_at: '' }],
    total: 1,
    page: 1,
    page_size: 20,
  }))
  const wrapper = mount(AnalysisContextDialog, {
    props: { show: true },
    global: {
      stubs: {
        Collapse: { template: '<div><slot /></div>' },
        CollapseItem: { template: '<div><slot /></div>' },
      },
    },
  })
  await flushPromises()
  const find = (placeholder: string) =>
    wrapper.findAllComponents(NSelect).find((c) => c.props('placeholder') === placeholder)!
  find('选择数据集').vm.$emit('update:value', 'main')
  await flushPromises()
  find('选择已解析版本').vm.$emit('update:value', 'main-v')
  await flushPromises()
  const related = find('退款表、产品表等')
  related.vm.$emit('update:value', ['refund'])
  await flushPromises()
  const selects = wrapper.findAllComponents(NSelect)
  selects.at(-1)!.vm.$emit('update:value', 'refund-v')
  await flushPromises()
  const confirm = wrapper.findAllComponents(NButton).find((b) => b.text() === '使用所选资料')!
  expect(confirm.props('disabled')).toBe(false)
  await confirm.trigger('click')
  const confirmation = wrapper.emitted<[{ label: string }]>('confirm')![0]![0]
  expect(confirmation.label).toContain('关联：refund · v1')
  let reject!: (error: Error) => void
  vi.mocked(listVersions).mockReturnValue(new Promise((_resolve, rejecter) => (reject = rejecter)))
  related.vm.$emit('update:value', ['refund', 'lookup'])
  await flushPromises()
  expect(confirm.props('disabled')).toBe(true)
  reject(new Error('关联版本不可用'))
  await flushPromises()
  expect(confirm.props('disabled')).toBe(true)
  wrapper.unmount()
})
