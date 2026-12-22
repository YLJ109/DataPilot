import { onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getAgentServiceStatus, getTask, listTasks, type Task } from './api'

export function useAnalysis() {
  const route = useRoute()
  const router = useRouter()
  const tasks = ref<Task[]>([])
  const task = ref<Task | null>(null)
  const error = ref('')
  const busy = ref(false)
  const loading = ref(false)
  const page = ref(1)
  const total = ref(0)
  const search = ref('')
  const query = ref('')
  const disconnected = ref(false)
  const serviceState = ref<'checking' | 'online' | 'offline' | 'unknown'>('checking')
  let serviceController: AbortController | undefined
  let serviceRequest = 0
  let servicePending = false
  let disposed = false
  let source: EventSource | undefined
  let controller: AbortController | undefined
  let listController: AbortController | undefined
  let timer: ReturnType<typeof setInterval> | undefined
  let generation = 0
  let taskPending = false
  let listPending = false

  async function refreshServiceStatus() {
    const current = ++serviceRequest
    serviceController?.abort()
    const request = new AbortController()
    serviceController = request
    servicePending = true
    try {
      const result = await getAgentServiceStatus(request.signal)
      if (!disposed && current === serviceRequest && !request.signal.aborted)
        serviceState.value = result.available
          ? 'online'
          : result.reason === 'worker_offline'
            ? 'offline'
            : 'unknown'
    } catch {
      if (!disposed && current === serviceRequest && !request.signal.aborted)
        serviceState.value = 'unknown'
    } finally {
      if (current === serviceRequest) servicePending = false
    }
  }
  void refreshServiceStatus()
  const serviceTimer = setInterval(() => {
    if (!document.hidden && !servicePending) void refreshServiceStatus()
  }, 10_000)

  async function refreshList() {
    listController?.abort()
    const request = new AbortController()
    listController = request
    listPending = true
    try {
      const result = await listTasks(page.value, request.signal, query.value, '', true)
      if (!request.signal.aborted) {
        tasks.value = result.items
        total.value = result.total
      }
    } catch (reason) {
      if (!request.signal.aborted)
        error.value = reason instanceof Error ? reason.message : '任务列表加载失败'
    } finally {
      if (listController === request) listPending = false
    }
  }
  async function refreshTask() {
    const id = String(route.params.id || '')
    if (!id) return
    const current = generation
    controller?.abort()
    const request = new AbortController()
    controller = request
    taskPending = true
    try {
      const result = await getTask(id, request.signal)
      if (current === generation && !request.signal.aborted) task.value = result
    } catch (reason) {
      if (!request.signal.aborted && current === generation)
        error.value = reason instanceof Error ? reason.message : '任务加载失败'
    } finally {
      if (controller === request) taskPending = false
    }
  }
  function refreshSnapshots() {
    if (disposed) return
    if (!taskPending) void refreshTask()
    if (!listPending) void refreshList()
  }
  function closeStream() {
    source?.close()
    source = undefined
    if (timer) clearInterval(timer)
    timer = undefined
  }
  watch(
    () => route.params.id,
    async (id) => {
      generation++
      controller?.abort()
      closeStream()
      task.value = null
      error.value = ''
      disconnected.value = false
      if (!id) return
      loading.value = true
      const current = generation
      await refreshTask()
      if (current !== generation) return
      loading.value = false
      source = new EventSource(`/api/v1/tasks/${encodeURIComponent(String(id))}/stream`, {
        withCredentials: true,
      })
      source.addEventListener('task_event', () => {
        if (disposed || current !== generation) return
        disconnected.value = false
        refreshSnapshots()
      })
      source.addEventListener('session_expired', () => {
        if (disposed || current !== generation) return
        closeStream()
        error.value = '会话已失效，请重新登录'
      })
      source.onopen = () => {
        if (disposed || current !== generation) return
        disconnected.value = false
        refreshSnapshots()
      }
      source.onerror = () => {
        if (disposed || current !== generation) return
        disconnected.value = true
      }
      timer = setInterval(() => {
        if (document.hidden) return
        if (
          disconnected.value ||
          ['pending', 'running', 'cancelling'].includes(task.value?.status || '')
        )
          refreshSnapshots()
      }, 5000)
    },
    { immediate: true },
  )
  watch(
    [page, query],
    () => {
      void refreshList()
    },
    { immediate: true },
  )
  async function action(operation: () => Promise<Task>) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      const result = await operation()
      await router.push(`/analysis/${result.id}`)
      await refreshTask()
      await refreshList()
      return result
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : '操作失败'
    } finally {
      busy.value = false
    }
  }
  function applySearch() {
    const unchanged = page.value === 1 && query.value === search.value
    page.value = 1
    query.value = search.value
    if (unchanged) void refreshList()
  }
  onBeforeUnmount(() => {
    disposed = true
    serviceRequest++
    serviceController?.abort()
    clearInterval(serviceTimer)
    generation++
    controller?.abort()
    listController?.abort()
    closeStream()
  })
  return {
    tasks,
    task,
    error,
    busy,
    loading,
    page,
    total,
    disconnected,
    serviceState,
    refreshServiceStatus,
    search,
    applySearch,
    refreshList,
    refreshTask,
    action,
  }
}
