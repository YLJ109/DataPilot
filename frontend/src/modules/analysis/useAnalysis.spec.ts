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

class SilentEventSource {
  static latest: SilentEventSource
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  close = vi.fn<() => void>()
  listeners = new Map<string, () => void>()
  constructor() {
    SilentEventSource.latest = this
  }
  addEventListener(kind: string, callback: () => void) {
    this.listeners.set(kind, callback)
  }
}
function snapshot(status: string): Task {
  return {
    id: 'silent',
    status,
    phase: 'execution',
    question: '统计金额',
    dataset_id: 'data',
    dataset_version_id: 'version',
    related_inputs: [],
    knowledge_version_ids: [],
    plan_revision: 1,
    approved_revision: 1,
    plan: null,
    result: null,
    error_code: null,
    created_at: '2026-12-14T00:00:00Z',
    messages:
      status === 'awaiting_input'
        ? [
            {
              id: 1,
              role: 'assistant',
              content: '统计完成，请补充业务口径。',
              revision: 1,
              created_at: '2026-12-14T00:00:05Z',
            },
          ]
        : [],
  }
}
async function silentPage(status = 'running') {
  vi.useFakeTimers()
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  vi.stubGlobal('EventSource', SilentEventSource)
  vi.mocked(getTask).mockResolvedValue(snapshot(status))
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
  await router.push('/analysis/silent')
  const wrapper = mount(view, { global: { plugins: [router] } })
  await flushPromises()
  return { state, wrapper, stream: SilentEventSource.latest }
}
it.each(['pending', 'running', 'cancelling'])(
  'SSE连着但没有事件时%s任务5秒兜底同步回复和列表',
  async (status) => {
    const { state, wrapper } = await silentPage(status)
    const completed = snapshot('awaiting_input')
    vi.mocked(getTask).mockResolvedValue(completed)
    vi.mocked(listTasks).mockResolvedValue({ items: [completed], total: 1, page: 1, page_size: 20 })
    expect(state.disconnected.value).toBe(false)
    await vi.advanceTimersByTimeAsync(5000)
    expect(state.task.value?.status).toBe('awaiting_input')
    expect(state.task.value?.messages?.[0]?.content).toBe('统计完成，请补充业务口径。')
    expect(state.tasks.value[0]?.status).toBe('awaiting_input')
    expect(getTask).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(15000)
    expect(getTask).toHaveBeenCalledTimes(2)
    expect(listTasks).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  },
)
it('兜底刷新不会重叠或每5秒中断仍在等待的请求，卸载停止轮询并取消', async () => {
  const { wrapper, stream } = await silentPage()
  let resolveTask!: (task: Task) => void
  let resolveList!: (page: Awaited<ReturnType<typeof listTasks>>) => void
  vi.mocked(getTask).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveTask = resolve
      }),
  )
  vi.mocked(listTasks).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveList = resolve
      }),
  )
  await vi.advanceTimersByTimeAsync(5000)
  const taskSignal = vi.mocked(getTask).mock.calls[1]![1]!
  const listSignal = vi.mocked(listTasks).mock.calls[1]![1]!
  stream.listeners.get('task_event')?.()
  await vi.advanceTimersByTimeAsync(15000)
  expect(getTask).toHaveBeenCalledTimes(2)
  expect(listTasks).toHaveBeenCalledTimes(2)
  expect(taskSignal.aborted).toBe(false)
  expect(listSignal.aborted).toBe(false)
  wrapper.unmount()
  expect(taskSignal.aborted).toBe(true)
  expect(listSignal.aborted).toBe(true)
  expect(stream.close).toHaveBeenCalledOnce()
  resolveTask(snapshot('awaiting_input'))
  resolveList({ items: [], total: 0, page: 1, page_size: 20 })
  await vi.advanceTimersByTimeAsync(20000)
  stream.onopen?.()
  stream.listeners.get('task_event')?.()
  expect(getTask).toHaveBeenCalledTimes(2)
  expect(listTasks).toHaveBeenCalledTimes(2)
})
it('稳定态不持续请求，重新连接时主动追赶快照；隐藏页面不轮询', async () => {
  const { state, wrapper, stream } = await silentPage('awaiting_input')
  await vi.advanceTimersByTimeAsync(15000)
  expect(getTask).toHaveBeenCalledTimes(1)
  expect(listTasks).toHaveBeenCalledTimes(1)
  vi.mocked(getTask).mockResolvedValue(snapshot('failed'))
  stream.onopen?.()
  await flushPromises()
  expect(state.task.value?.status).toBe('failed')
  expect(getTask).toHaveBeenCalledTimes(2)
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
  stream.onerror?.()
  await vi.advanceTimersByTimeAsync(5000)
  expect(getTask).toHaveBeenCalledTimes(2)
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  await vi.advanceTimersByTimeAsync(5000)
  expect(getTask).toHaveBeenCalledTimes(3)
  expect(listTasks).toHaveBeenCalledTimes(3)
  wrapper.unmount()
})
