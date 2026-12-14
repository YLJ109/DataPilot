import { onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '@/shared/errors'
import { useSessionStore } from '@/modules/identity/session'
import {
  createDataset,
  deleteDataset,
  listDatasets,
  renameDataset,
  type DatasetItem,
  type DatasetQuery,
} from './api'

/** 页面状态、请求与生命周期；视图只负责呈现和事件绑定。 */
export function useDatasets() {
  const route = useRoute()
  const router = useRouter()
  const session = useSessionStore()
  const query = reactive<DatasetQuery>({
    q: String(route.query.q || '').slice(0, 120),
    status: ['empty', 'uploaded', 'processing', 'ready', 'failed'].includes(
      String(route.query.status),
    )
      ? String(route.query.status)
      : '',
    sort: route.query.sort === 'name' ? 'name' : 'recent',
    page: Math.max(1, Math.min(100000, Math.floor(Number(route.query.page) || 1))),
    page_size: 20,
  })
  const items = ref<DatasetItem[]>([])
  const selected = ref<DatasetItem | null>(null)
  const total = ref(0)
  const loading = ref(false)
  const errorMessage = ref('')
  const notice = ref('')
  const dialogMode = ref<'create' | 'rename' | 'delete' | null>(null)
  const dialogBusy = ref(false)
  const dialogError = ref('')
  let noticeTimer: ReturnType<typeof setTimeout> | undefined
  watch(notice, () => {
    clearTimeout(noticeTimer)
    if (notice.value)
      noticeTimer = setTimeout(() => {
        notice.value = ''
      }, 3000)
  })
  let alive = true
  let revision = 0
  let controller: AbortController | undefined
  async function unauthorized() {
    session.expire()
    await router.replace('/login')
  }
  function errorText(error: unknown) {
    if (error instanceof ApiError && error.status === 401) void unauthorized()
    return error instanceof Error ? error.message : '请求失败，请稍后重试'
  }
  async function load(quiet = false) {
    const current = ++revision
    controller?.abort()
    controller = new AbortController()
    if (!quiet) {
      loading.value = true
      errorMessage.value = ''
    }
    try {
      const result = await listDatasets(query, controller.signal)
      if (!alive || current !== revision) return
      items.value = result.items
      total.value = result.total
      if (!items.value.some((item) => item.id === selected.value?.id))
        selected.value = items.value[0] || null
      else selected.value = items.value.find((item) => item.id === selected.value?.id) || null
      const lastPage = Math.max(1, Math.ceil(result.total / query.page_size))
      if (query.page > lastPage) {
        query.page = lastPage
        await apply(false)
      }
    } catch (error) {
      if (
        alive &&
        current === revision &&
        !(error instanceof ApiError && error.code === 'request_cancelled')
      )
        errorMessage.value = errorText(error)
    } finally {
      if (alive && current === revision) loading.value = false
    }
  }
  async function apply(reset = true) {
    if (reset) query.page = 1
    await router.replace({
      path: '/datasets',
      query: {
        q: query.q || undefined,
        status: query.status || undefined,
        sort: query.sort === 'name' ? 'name' : undefined,
        page: query.page > 1 ? query.page : undefined,
      },
    })
    await load()
  }
  async function reset() {
    query.q = ''
    query.status = ''
    query.sort = 'recent'
    await apply()
  }
  async function changePage(value: number) {
    query.page = value
    await apply(false)
  }
  function open(mode: 'create' | 'rename' | 'delete') {
    dialogError.value = ''
    dialogMode.value = mode
  }
  async function confirm(name: string) {
    if (dialogBusy.value) return
    dialogBusy.value = true
    dialogError.value = ''
    notice.value = ''
    try {
      if (dialogMode.value === 'create') {
        const result = await createDataset(name)
        if (!alive) return
        query.q = ''
        query.status = ''
        query.sort = 'recent'
        query.page = 1
        selected.value = { ...result, version_count: 0, latest_status: null }
        notice.value = '数据集已创建'
      } else if (selected.value && dialogMode.value === 'rename') {
        await renameDataset(selected.value.id, name)
        notice.value = '名称已更新'
      } else if (selected.value && dialogMode.value === 'delete') {
        await deleteDataset(selected.value.id)
        selected.value = null
        notice.value = '数据集已删除'
      }
      if (!alive) return
      dialogMode.value = null
      await apply(false)
    } catch (error) {
      if (alive) dialogError.value = errorText(error)
    } finally {
      if (alive) dialogBusy.value = false
    }
  }
  watch(
    () => route.query,
    (params) => {
      if (route.path !== '/datasets') return
      const next = {
        q: String(params.q || '').slice(0, 120),
        status: ['empty', 'uploaded', 'processing', 'ready', 'failed'].includes(
          String(params.status),
        )
          ? String(params.status)
          : '',
        sort: params.sort === 'name' ? ('name' as const) : ('recent' as const),
        page: Math.max(1, Math.min(100000, Math.floor(Number(params.page) || 1))),
      }
      if (
        next.q !== query.q ||
        next.status !== query.status ||
        next.sort !== query.sort ||
        next.page !== query.page
      ) {
        Object.assign(query, next)
        void load()
      }
    },
  )
  onMounted(() => {
    void load()
  })
  onBeforeUnmount(() => {
    clearTimeout(noticeTimer)
    alive = false
    controller?.abort()
  })

  return {
    query,
    items,
    selected,
    total,
    loading,
    errorMessage,
    notice,
    dialogMode,
    dialogBusy,
    dialogError,
    unauthorized,
    load,
    apply,
    reset,
    changePage,
    open,
    confirm,
  }
}
