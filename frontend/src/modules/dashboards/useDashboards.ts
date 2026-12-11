import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { listWorkflows, type Workflow } from '@/modules/workflows/api'
import { ApiError } from '@/shared/errors'
import { listReports, type Report } from '@/modules/reports/api'
import {
  createDashboard,
  deleteDashboard,
  getDashboard,
  listDashboards,
  updateDashboard,
  type Dashboard,
  type DashboardDetail,
  type DashboardSpec,
} from './api'

const copy = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const message = (reason: unknown, fallback: string) =>
  reason instanceof Error ? reason.message : fallback

export function useDashboards() {
  const route = useRoute(),
    router = useRouter()
  const page = ref(1),
    query = ref(''),
    search = ref(''),
    total = ref(0)
  const items = ref<Dashboard[]>([]),
    detail = ref<DashboardDetail | null>(null)
  const loading = ref(false),
    error = ref(''),
    busy = ref(false)
  const editorOpen = ref(false),
    editorError = ref(''),
    conflict = ref(false),
    revisionNotice = ref('')
  const editing = ref<{ id: string; revision: number } | null>(null)
  const draft = ref<DashboardSpec>({ name: '', widgets: [] })
  const reports = ref<Report[]>([]),
    reportsLoading = ref(false),
    reportsError = ref('')
  const reportPage = ref(1),
    reportQuery = ref(''),
    reportTotal = ref(0)
  const workflows = ref<Workflow[]>([]),
    workflowsLoading = ref(false),
    workflowsError = ref('')
  let workflowSerial = 0
  const workflowOptions = (reportId: string) =>
    workflows.value
      .filter((w) => w.template.source_report_id === reportId && w.status !== 'archived')
      .map((w) => ({ label: w.name, value: w.id }))
  function changeReport(index: number, value: string) {
    const w = draft.value.widgets[index]
    if (w) {
      w.report_id = value
      w.workflow_id = null
      w.report_policy = 'pinned'
    }
  }
  function changePolicy(index: number, value: 'pinned' | 'workflow_latest') {
    const w = draft.value.widgets[index]
    if (w) {
      w.report_policy = value
      if (value === 'pinned') w.workflow_id = null
    }
  }
  async function loadWorkflows() {
    const serial = ++workflowSerial
    workflowsLoading.value = true
    workflowsError.value = ''
    try {
      const rows = await listWorkflows()
      if (serial === workflowSerial) workflows.value = rows
    } catch (reason) {
      if (serial === workflowSerial) workflowsError.value = message(reason, '工作流选项加载失败')
    } finally {
      if (serial === workflowSerial) workflowsLoading.value = false
    }
  }
  const removeTarget = ref<Dashboard | null>(null)
  let controller: AbortController | undefined, reportController: AbortController | undefined
  const selectedId = computed(() => (typeof route.params.id === 'string' ? route.params.id : ''))
  const validDraft = computed(
    () =>
      !!draft.value.name.trim() &&
      draft.value.widgets.every(
        (item) =>
          !!item.report_id && (item.report_policy !== 'workflow_latest' || !!item.workflow_id),
      ) &&
      draft.value.widgets.length <= 12,
  )
  const reportOptions = computed(() => {
    const names = new Map<string, string>()
    for (const widget of detail.value?.resolved_widgets || [])
      if (widget.report) names.set(widget.report.id, widget.report.title)
    for (const report of reports.value) names.set(report.id, report.title)
    for (const widget of draft.value.widgets)
      if (widget.report_id && !names.has(widget.report_id))
        names.set(widget.report_id, `已选报告 · ${widget.report_id.slice(0, 8)}`)
    return [...names].map(([value, label]) => ({ value, label }))
  })

  async function load() {
    controller?.abort()
    const request = new AbortController()
    controller = request
    loading.value = true
    error.value = ''
    detail.value = null
    try {
      if (selectedId.value) {
        const result = await getDashboard(selectedId.value, request.signal)
        if (!request.signal.aborted) detail.value = result
      } else {
        const result = await listDashboards(page.value, query.value, request.signal)
        if (!request.signal.aborted) {
          const lastPage = Math.max(1, Math.ceil(result.total / 20))
          if (page.value > lastPage) {
            page.value = lastPage
            return
          }
          items.value = result.items
          total.value = result.total
        }
      }
    } catch (reason) {
      if (!request.signal.aborted) error.value = message(reason, '看板加载失败')
    } finally {
      if (!request.signal.aborted) loading.value = false
    }
  }
  function submitSearch() {
    const unchanged = page.value === 1 && query.value === search.value.trim()
    page.value = 1
    query.value = search.value.trim()
    if (unchanged) void load()
  }
  async function loadReports(reset = false, value = reportQuery.value) {
    if (reset) {
      reportPage.value = 1
      reportQuery.value = value.slice(0, 200)
    }
    reportController?.abort()
    const request = new AbortController()
    reportController = request
    reportsLoading.value = true
    reportsError.value = ''
    try {
      const result = await listReports(reportPage.value, reportQuery.value, request.signal)
      if (!request.signal.aborted) {
        reports.value = result.items.filter((item) => item.status === 'published')
        reportTotal.value = result.total
      }
    } catch (reason) {
      if (!request.signal.aborted) reportsError.value = message(reason, '报告选项加载失败')
    } finally {
      if (!request.signal.aborted) reportsLoading.value = false
    }
  }
  function openEditor(record?: Dashboard) {
    editing.value = record ? { id: record.id, revision: record.revision } : null
    draft.value = record
      ? copy({ name: record.name, widgets: record.widgets })
      : { name: '', widgets: [] }
    editorError.value = ''
    revisionNotice.value = ''
    conflict.value = false
    editorOpen.value = true
    void loadReports(true, '')
    void loadWorkflows()
  }
  function addWidget() {
    if (draft.value.widgets.length < 12)
      draft.value.widgets.push({
        id: crypto.randomUUID(),
        report_id: '',
        report_policy: 'pinned',
        workflow_id: null,
        title: '',
        kind: 'summary',
        span: 1,
      })
  }
  function moveWidget(index: number, offset: number) {
    const target = index + offset
    if (target < 0 || target >= draft.value.widgets.length) return
    const [widget] = draft.value.widgets.splice(index, 1)
    if (widget) draft.value.widgets.splice(target, 0, widget)
  }
  async function rebaseRevision() {
    if (!editing.value || busy.value) return
    busy.value = true
    try {
      const latest = await getDashboard(editing.value.id)
      editing.value.revision = latest.revision
      conflict.value = false
      editorError.value = ''
      revisionNotice.value = `已读取版本 ${latest.revision}，当前编辑保持不变；再次保存会以当前内容替换该版本布局。`
    } catch (reason) {
      editorError.value = message(reason, '最新版本读取失败')
    } finally {
      busy.value = false
    }
  }
  async function save() {
    if (!validDraft.value || busy.value || conflict.value) return
    busy.value = true
    editorError.value = ''
    try {
      const spec = copy({ ...draft.value, name: draft.value.name.trim() })
      const result = editing.value
        ? await updateDashboard(editing.value.id, { ...spec, revision: editing.value.revision })
        : await createDashboard(spec)
      editorOpen.value = false
      if (selectedId.value === result.id) await load()
      else await router.push(`/dashboards/${result.id}`)
    } catch (reason) {
      conflict.value =
        reason instanceof ApiError && reason.status === 409 && reason.code === 'revision_conflict'
      editorError.value = conflict.value
        ? '看板已被其他操作修改，当前编辑内容已保留。'
        : message(reason, '看板保存失败')
    } finally {
      busy.value = false
    }
  }
  async function remove() {
    if (!removeTarget.value || busy.value) return
    busy.value = true
    error.value = ''
    try {
      await deleteDashboard(removeTarget.value.id)
      removeTarget.value = null
      if (selectedId.value) await router.push('/dashboards')
      else {
        if (items.value.length === 1 && page.value > 1) page.value--
        else await load()
      }
    } catch (reason) {
      error.value = message(reason, '删除看板失败')
    } finally {
      busy.value = false
    }
  }
  watch([selectedId, page, query], load, { immediate: true })
  onBeforeUnmount(() => {
    controller?.abort()
    reportController?.abort()
    workflowSerial++
  })
  return {
    workflowsLoading,
    workflowsError,
    workflowOptions,
    loadWorkflows,
    changeReport,
    changePolicy,
    page,
    search,
    total,
    items,
    detail,
    loading,
    error,
    busy,
    selectedId,
    editorOpen,
    editorError,
    conflict,
    editing,
    draft,
    validDraft,
    revisionNotice,
    reportsLoading,
    reportsError,
    reportOptions,
    reportPage,
    reportTotal,
    removeTarget,
    load,
    submitSearch,
    loadReports,
    openEditor,
    addWidget,
    moveWidget,
    rebaseRevision,
    save,
    remove,
  }
}
