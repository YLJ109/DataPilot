import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useAnalysis } from './useAnalysis'
import {
  getAgentServiceStatus,
  getTask,
  listTasks,
  type AgentServiceStatus,
  type Task,
} from './api'

vi.mock('./api', () => ({
  getAgentServiceStatus: vi.fn<typeof getAgentServiceStatus>(),
  getTask: vi.fn<typeof getTask>(),
  listTasks: vi.fn<typeof listTasks>(),
}))
beforeEach(() => {
  vi.mocked(getAgentServiceStatus).mockResolvedValue({ available: true, reason: null })
  vi.mocked(listTasks).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.resetAllMocks()
  vi.useRealTimers()
})

describe('分析工作台切换任务', () => {
  it('旧请求晚到不会覆盖新任务，并在离开页面时关闭事件连接', async () => {
    const close = vi.fn<() => void>()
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

it('服务状态轮询不会被旧响应覆盖，卸载后停止轮询并取消请求', async () => {
  vi.useFakeTimers()
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  let resolveFirst!: (value: AgentServiceStatus) => void
  vi.mocked(getAgentServiceStatus).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveFirst = resolve
      }),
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
    routes: [{ path: '/analysis', component: view }],
  })
  await router.push('/analysis')
  const wrapper = mount(view, { global: { plugins: [router] } })
  await flushPromises()
  expect(state.serviceState.value).toBe('checking')
  await state.refreshServiceStatus()
  expect(state.serviceState.value).toBe('online')
  resolveFirst({ available: false, reason: 'worker_offline' })
  await flushPromises()
  expect(state.serviceState.value).toBe('online')
  vi.mocked(getAgentServiceStatus).mockResolvedValue({ available: false, reason: 'worker_offline' })
  await vi.advanceTimersByTimeAsync(10_000)
  expect(state.serviceState.value).toBe('offline')
  expect(getAgentServiceStatus).toHaveBeenCalledTimes(3)
  const signal = vi.mocked(getAgentServiceStatus).mock.calls[2]![0]!
  wrapper.unmount()
  expect(signal.aborted).toBe(true)
  await vi.advanceTimersByTimeAsync(30_000)
  expect(getAgentServiceStatus).toHaveBeenCalledTimes(3)
})
