import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { defineComponent, h } from 'vue'
import { useKnowledge } from './useKnowledge'
import * as api from './api'
vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  listDocuments: vi.fn<typeof api.listDocuments>(),
  getKnowledgeSummary: vi.fn<typeof api.getKnowledgeSummary>(),
  listChunks: vi.fn<typeof api.listChunks>(),
  retrieveEvidence: vi.fn<typeof api.retrieveEvidence>(),
  answerQuestion: vi.fn<typeof api.answerQuestion>(),
}))
let state: ReturnType<typeof useKnowledge>, wrapper: VueWrapper
const doc = (id: string) =>
  ({ id, title: id, versions: [{ id: `v-${id}`, business_scope: id }] }) as api.KnowledgeDocument
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((r) => {
    resolve = r
  })
  return { promise, resolve }
}
beforeEach(async () => {
  vi.resetAllMocks()
  vi.mocked(api.listDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
  vi.mocked(api.getKnowledgeSummary).mockResolvedValue({} as never)
  vi.mocked(api.listChunks).mockResolvedValue({ items: [], total: 0 } as never)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', component: { template: '<div/>' } }],
  })
  await router.push('/')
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
  state.selectDoc(doc('A'))
  state.question.value = 'A question'
})
afterEach(() => wrapper.unmount())
it('old document answer must not contaminate newly selected document', async () => {
  const old = deferred<api.KnowledgeAnswer>()
  vi.mocked(api.answerQuestion).mockReturnValue(old.promise)
  const pending = state.generate()
  state.selectDoc(doc('B'))
  old.resolve({ answer: 'A answer', insufficient: false, citations: [] })
  await pending
  expect(state.selectedDoc.value?.id).toBe('B')
  expect(state.answerText.value).toBe('')
})
it('old question evidence must not overwrite current question', async () => {
  const old = deferred<api.EvidenceHit[]>()
  vi.mocked(api.retrieveEvidence).mockReturnValue(old.promise)
  const pending = state.search()
  state.question.value = 'B question'
  old.resolve([{ version_id: 'v-A' } as api.EvidenceHit])
  await pending
  expect(state.evidence.value).toEqual([])
  expect(state.evidenceStatus.value).toBe('')
})
it('a later retrieval owns results when an earlier answer finishes last', async () => {
  const old = deferred<api.KnowledgeAnswer>()
  vi.mocked(api.answerQuestion).mockReturnValue(old.promise)
  vi.mocked(api.retrieveEvidence).mockResolvedValue([{ id: 'new-evidence' } as api.EvidenceHit])
  const pending = state.generate()
  await state.search()
  old.resolve({ answer: 'outdated answer', insufficient: false, citations: [] })
  await pending
  expect(state.answerText.value).toBe('')
  expect(state.evidence.value[0]?.id).toBe('new-evidence')
})
it('old version answer must not appear after changing versions', async () => {
  const old = deferred<api.KnowledgeAnswer>()
  vi.mocked(api.answerQuestion).mockReturnValue(old.promise)
  const pending = state.generate()
  state.selectedDoc.value!.versions.push({ ...doc('B').versions[0]! })
  state.selectedVersionId.value = 'v-B'
  await state.switchVersion()
  old.resolve({ answer: 'A answer', insufficient: false, citations: [] })
  await pending
  expect(state.answerText.value).toBe('')
})
