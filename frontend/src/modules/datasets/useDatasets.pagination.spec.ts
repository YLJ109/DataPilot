import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createRouter, createMemoryHistory } from 'vue-router'
import { defineComponent, h } from 'vue'
import { useDatasets } from './useDatasets'
import { listDatasets } from './api'
vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  listDatasets: vi.fn<typeof listDatasets>(),
}))
let wrapper: VueWrapper
beforeEach(() => vi.resetAllMocks())
afterEach(() => wrapper.unmount())
async function open(page: string, total: number) {
  const pages: number[] = []
  vi.mocked(listDatasets).mockImplementation(async (query) => {
    pages.push(query.page)
    return { items: [], total, page: query.page, page_size: 20 }
  })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/datasets', component: { template: '<div/>' } }],
  })
  await router.push(`/datasets?page=${page}`)
  let state!: ReturnType<typeof useDatasets>
  wrapper = mount(
    defineComponent({
      setup() {
        state = useDatasets()
        return () => h('div')
      },
    }),
    { global: { plugins: [createPinia(), router] } },
  )
  await flushPromises()
  return { pages, router, state }
}
it('a distant empty page jumps directly to the first page with two requests', async () => {
  const { pages, router, state } = await open('100000', 0)
  expect(pages).toEqual([100000, 1])
  expect(state.query.page).toBe(1)
  expect(router.currentRoute.value.query.page).toBeUndefined()
})
it('an outdated page jumps directly to the last available page and updates its URL', async () => {
  const { pages, router, state } = await open('500', 41)
  expect(pages).toEqual([500, 3])
  expect(state.query.page).toBe(3)
  expect(router.currentRoute.value.query.page).toBe('3')
})
it('a fractional URL page is normalized before the first request', async () => {
  const { pages } = await open('1.5', 0)
  expect(pages).toEqual([1])
})
