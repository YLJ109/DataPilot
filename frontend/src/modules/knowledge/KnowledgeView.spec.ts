import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import KnowledgeView from './KnowledgeView.vue'
import { NCheckbox, NDropdown, NPagination } from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import { listChunks, listDocuments, getKnowledgeSummary } from './api'

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return {
    ...original,
    getKnowledgeSummary: vi.fn<typeof original.getKnowledgeSummary>(),
    listDocuments: vi.fn<typeof original.listDocuments>(),
    listChunks: vi.fn<typeof original.listChunks>(),
  }
})

const document = {
  id: 'doc-1',
  title: '销售口径说明',
  created_at: '2026-12-08T00:00:00Z',
  versions: [
    {
      id: 'ver-1',
      version_no: 1,
      trust_level: 'reference' as const,
      business_scope: '电商销售',
      source_description: '财务部口径',
      dataset_id: null,
      valid_from: '2026-12-01T00:00:00Z',
      valid_until: null,
      chunk_count: 2,
      index_status: 'ready',
      is_active: true,
      created_at: '2026-12-08T00:00:00Z',
    },
  ],
}

const wrappers: ReturnType<typeof mount>[] = []
async function page() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/knowledge', component: KnowledgeView }],
  })
  await router.push('/knowledge')
  const wrapper = mount(KnowledgeView, { global: { plugins: [createPinia(), router] } })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(getKnowledgeSummary).mockResolvedValue({
    documents_total: 1,
    versions_total: 1,
    chunks_total: 2,
    needs_review_versions: 0,
    indexed_versions: 1,
  })
  vi.mocked(listDocuments).mockResolvedValue({
    items: [document],
    total: 1,
    page: 1,
    page_size: 20,
  })
  vi.mocked(listChunks).mockResolvedValue({
    version_id: 'ver-1',
    items: [
      { id: 'c1', chunk_index: 0, content: '退款按订单金额统计', headings: { h1: '规则' } },
      { id: 'c2', chunk_index: 1, content: '保留两位小数', headings: {} },
    ],
    total: 2,
    page: 1,
    page_size: 20,
  })
})
afterEach(() => wrappers.splice(0).forEach((wrapper) => wrapper.unmount()))

describe('知识库页面', () => {
  it('归档资料按需打开详情恢复', async () => {
    const wrapper = await page()
    wrapper.getComponent(NCheckbox).vm.$emit('update:checked', true)
    await flushPromises()
    await wrapper.get('.document-link').trigger('click')
    await flushPromises()
    expect(globalThis.document.body.textContent).toContain('恢复资料')
    expect(wrapper.find('.knowledge-detail').exists()).toBe(false)
  })
  it('资料信息按需打开，不挤占片段阅读区', async () => {
    const wrapper = await page()
    expect(wrapper.text()).not.toContain('财务部口径')
    await wrapper.get('.document-link').trigger('click')
    await flushPromises()
    wrapper.getComponent(NDropdown).vm.$emit('select', 'info')
    await flushPromises()
    const dialog = wrapper
      .findAllComponents(AppModal)
      .find((item) => item.props('title') === '资料信息')!
    expect(dialog.props('show')).toBe(true)
    expect(globalThis.document.querySelector('[aria-label="资料信息"]')?.textContent).toContain(
      '财务部口径',
    )
  })

  it('资料列表分页请求后端，不只过滤当前页', async () => {
    vi.mocked(listDocuments).mockResolvedValue({
      items: [document],
      total: 21,
      page: 1,
      page_size: 20,
    })
    const wrapper = await page()
    wrapper.getComponent(NPagination).vm.$emit('update:page', 2)
    await flushPromises()
    expect(listDocuments).toHaveBeenLastCalledWith(2, expect.anything(), '', false)
  })
  it('展示接口返回的文档与片段，不生成模拟数据', async () => {
    const wrapper = await page()
    expect(listDocuments).toHaveBeenCalledTimes(1)
    expect(listChunks).toHaveBeenCalledWith('ver-1', 1, expect.anything())
    expect(wrapper.text()).toContain('销售口径说明')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.find('.knowledge-detail').exists()).toBe(false)
    await wrapper.get('.document-link').trigger('click')
    await flushPromises()
    expect(globalThis.document.body.textContent).toContain('退款按订单金额统计')
  })

  it('空列表显示导入引导而不是假数据', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
    vi.mocked(listChunks).mockResolvedValue({
      version_id: '',
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
    })
    const wrapper = await page()
    expect(wrapper.text()).toContain('知识库还没有资料')
    expect(listChunks).not.toHaveBeenCalled()
  })
})
