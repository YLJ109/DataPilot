import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useAnalysis } from './useAnalysis'
import { getTask, listTasks, type Task } from './api'

vi.mock('./api', () => ({ getTask: vi.fn(), listTasks: vi.fn() }))
afterEach(() => vi.unstubAllGlobals())

describe('分析工作台切换任务', () => {
  it('旧请求晚到不会覆盖新任务，并在离开页面时关闭事件连接', async () => {
    const close = vi.fn()
    vi.stubGlobal(
      'EventSource',
      class {
        close = close
        addEventListener() {}
      },
    )
    vi.mocked(listTasks).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
    let resolveFirst!: (task: Task) => void
    vi.mocked(getTask).mockImplementation((id) =>
      id === 'first'
        ? new Promise((resolve) => {
            resolveFirst = resolve
          })
        : Promise.resolve({ id: 'second' } as Task),
    )
    let state!: ReturnType<typeof useAnalysis>
    const view = defineComponent({
      setup() {
        state = useAnalysis()
        return () => h('div')
      },
    })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/analysis/:id', component: view }],
    })
    await router.push('/analysis/first')
    const wrapper = mount(view, { global: { plugins: [router] } })
    await router.push('/analysis/second')
    await flushPromises()
    resolveFirst({ id: 'first' } as Task)
    await flushPromises()
    expect(state.task.value?.id).toBe('second')
    wrapper.unmount()
    expect(close).toHaveBeenCalledOnce()
  })
})
