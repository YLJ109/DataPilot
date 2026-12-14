import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, h } from 'vue'
import { useKnowledge } from './useKnowledge'
import { listDocuments, getKnowledgeSummary, uploadDocument } from './api'
vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  listDocuments: vi.fn<typeof listDocuments>(),
  getKnowledgeSummary: vi.fn<typeof getKnowledgeSummary>(),
  uploadDocument: vi.fn<typeof uploadDocument>(),
}))
let wrapper: VueWrapper, state: ReturnType<typeof useKnowledge>
function choose(name: string, content = '合成资料') {
  state.chooseFile({ target: { files: [new File([content], name)] } } as unknown as Event)
}
beforeEach(async () => {
  vi.resetAllMocks()
  vi.mocked(listDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(getKnowledgeSummary).mockResolvedValue({
    documents_total: 0,
    versions_total: 0,
    chunks_total: 0,
    needs_review_versions: 0,
    indexed_versions: 0,
  })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/knowledge', component: { template: '<div />' } }],
  })
  await router.push('/knowledge')
  wrapper = mount(
    defineComponent({
      setup() {
        state = useKnowledge()
        return () => h('div')
      },
    }),
    { global: { plugins: [createPinia(), router] } },
  )
  await flushPromises()
  state.openUpload()
})
afterEach(() => wrapper.unmount())
it('文件名默认标题及真实文件来源，范围与生效时间不虚构', () => {
  choose('销售口径.md')
  expect(state.uploadForm.title).toBe('销售口径')
  expect(state.uploadForm.source_description).toBe('所选文件：销售口径.md')
  expect(state.uploadForm.business_scope).toBe('')
  expect(state.uploadForm.valid_from).toBe('')
  expect(state.uploadForm.valid_until).toBe('')
  choose('退款规则.txt')
  expect(state.uploadForm.title).toBe('退款规则')
  expect(state.uploadForm.source_description).toBe('所选文件：退款规则.txt')
  state.uploadForm.source_description = '财务发布原件'
  choose('新规则.md')
  expect(state.uploadForm.source_description).toBe('财务发布原件')
})
it('文件格式错误在导入弹窗错误内展示并可更正', () => {
  choose('口径.pdf')
  expect(state.uploadError.value).toContain('仅支持')
  expect(state.uploadFile.value).toBeNull()
  choose('口径.md')
  expect(state.uploadError.value).toBe('')
  expect(state.uploadFile.value?.name).toBe('口径.md')
})
it('缺少真实范围日期不能提交，失效时间早于生效不发HTTP', async () => {
  choose('口径.md')
  await state.submitUpload()
  expect(uploadDocument).not.toHaveBeenCalled()
  state.uploadForm.business_scope = '合成业务'
  state.uploadForm.valid_from = '2026-01-01T00:00'
  state.uploadForm.valid_until = '2025-12-31T00:00'
  await state.submitUpload()
  expect(uploadDocument).not.toHaveBeenCalled()
  expect(state.uploadError.value).toContain('失效时间须晚于')
})
it('最少填写范围与明确生效时间即可提交准确元数据，不调用索引', async () => {
  choose('口径.md')
  state.uploadForm.business_scope = '合成业务'
  state.uploadForm.valid_from = '2026-01-01T00:00'
  vi.mocked(uploadDocument).mockResolvedValue({} as Awaited<ReturnType<typeof uploadDocument>>)
  await state.submitUpload()
  expect(uploadDocument).toHaveBeenCalledWith(
    expect.objectContaining({
      title: '口径',
      source_description: '所选文件：口径.md',
      business_scope: '合成业务',
      valid_from: new Date('2026-01-01T00:00').toISOString(),
      valid_until: '',
    }),
    expect.any(File),
    expect.any(AbortSignal),
    undefined,
  )
})
