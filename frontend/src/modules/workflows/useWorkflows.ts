import { watch, computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { getReport, listReports, type Report } from '@/modules/reports/api'
import {
  supportsLatestReady,
  supportsRolling,
  supportsSourceRefresh,
  type VersionPolicy,
  archiveWorkflow,
  createWorkflow,
  getWorkflowSource,
  listWorkflowRuns,
  listWorkflows,
  pauseWorkflow,
  resumeWorkflow,
  runWorkflow,
  updateWorkflow,
  type Workflow,
  type WorkflowRun,
} from './api'

type Action = 'pause' | 'resume' | 'run' | 'archive'
const reasonText = (reason: unknown, fallback: string) =>
  reason instanceof Error ? reason.message : fallback

export function useWorkflows() {
  const items = ref<Workflow[]>([])
  const loading = ref(false)
  const error = ref('')
  const notice = ref('')
  const editorOpen = ref(false)
  const editing = ref<Workflow | null>(null)
  const editorBusy = ref(false)
  const editorError = ref('')
  const form = reactive({
    version_policy: 'pinned' as VersionPolicy,
    rolling_enabled: false,
    rolling_unit: 'month' as 'day' | 'week' | 'month',
    rolling_count: 1 as number | null,
    rolling_timezone: 'Asia/Shanghai' as 'UTC' | 'Asia/Shanghai',
    name: '',
    interval_minutes: 60 as number | null,
    max_runs: 10 as number | null,
    budget_yuan: 0 as number | null,
    execution_authorized: false,
  })
  const reports = ref<Report[]>([])
  const reportSearch = ref('')
  const reportQuery = ref('')
  const reportPage = ref(1)
  const reportTotal = ref(0)
  const reportsLoading = ref(false)
  const reportId = ref<string | null>(null)
  const selectedReport = ref<Report | null>(null)
  const sourceTaskId = ref<string | null>(null)
  const selectedPlan = ref<object | null>(null)
  const selectedRelated = ref<unknown[] | undefined>()
  const currentPlan = computed(() => editing.value?.template.plan || selectedPlan.value)
  const currentRelated = computed(() =>
    editing.value ? editing.value.template.related_inputs : selectedRelated.value,
  )
  const sourceRecipe = computed(() =>
    editing.value
      ? editing.value.template.source_refresh
      : selectedReport.value?.content?.source_query,
  )
  const canRoll = computed(() => supportsRolling(currentPlan.value, currentRelated.value))
  const canUseLatest = computed(() =>
    supportsLatestReady(currentPlan.value, currentRelated.value, form.rolling_enabled),
  )
  const canRequestRefresh = computed(
    () => supportsLatestReady(currentPlan.value, currentRelated.value) || canRoll.value,
  )
  const canRefresh = computed(() =>
    supportsSourceRefresh(currentPlan.value, currentRelated.value, sourceRecipe.value),
  )
  watch(canRoll, (allowed) => {
    if (!allowed) form.rolling_enabled = false
  })
  watch([canUseLatest, canRequestRefresh], ([latest, refresh]) => {
    if (
      (form.version_policy === 'latest_ready' && !latest) ||
      (form.version_policy === 'refresh_source' && !refresh)
    )
      form.version_policy = 'pinned'
  })
  const sourceLoading = ref(false)
  const action = ref<{ kind: Action; workflow: Workflow } | null>(null)
  const actionAuthorized = ref(false)
  const actionBusy = ref(false)
  const actionError = ref('')
  const historyOpen = ref(false)
  const historyWorkflow = ref<Workflow | null>(null)
  const history = ref<WorkflowRun[]>([])
  const historyPage = ref(1)
  const historyLoading = ref(false)
  const historyError = ref('')
  let listSerial = 0,
    reportSerial = 0,
    sourceSerial = 0,
    historySerial = 0
  let actionKey: string = crypto.randomUUID()
  const pendingKeys = new Map<string, string>()

  async function load() {
    const serial = ++listSerial
    loading.value = true
    error.value = ''
    try {
      const rows = await listWorkflows()
      if (serial === listSerial) items.value = rows
    } catch (reason) {
      if (serial === listSerial) error.value = reasonText(reason, '工作流加载失败')
    } finally {
      if (serial === listSerial) loading.value = false
    }
  }
  async function loadReports(page = 1, search = false) {
    if (search) reportQuery.value = reportSearch.value.trim()
    const serial = ++reportSerial
    reportPage.value = page
    reportsLoading.value = true
    editorError.value = ''
    try {
      const result = await listReports(page, reportQuery.value)
      if (serial === reportSerial) {
        reports.value = result.items
        reportTotal.value = result.total
      }
    } catch (reason) {
      if (serial === reportSerial) editorError.value = reasonText(reason, '来源报告加载失败')
    } finally {
      if (serial === reportSerial) reportsLoading.value = false
    }
  }
  function openCreate() {
    editing.value = null
    selectedPlan.value = null
    selectedRelated.value = undefined
    Object.assign(form, {
      version_policy: 'pinned',
      rolling_enabled: false,
      rolling_unit: 'month',
      rolling_count: 1,
      rolling_timezone: 'Asia/Shanghai',
      name: '',
      interval_minutes: 60,
      max_runs: 10,
      budget_yuan: 0,
      execution_authorized: false,
    })
    reportId.value = null
    selectedReport.value = null
    sourceTaskId.value = null
    sourceSerial++
    reportSearch.value = ''
    reportQuery.value = ''
    reports.value = []
    editorError.value = ''
    editorOpen.value = true
    void loadReports()
  }
  function openEdit(workflow: Workflow) {
    editing.value = workflow
    Object.assign(form, {
      version_policy: workflow.version_policy,
      rolling_enabled: !!workflow.template.rolling_period,
      rolling_unit: workflow.template.rolling_period?.unit || 'month',
      rolling_count: workflow.template.rolling_period?.count || 1,
      rolling_timezone: workflow.template.rolling_period?.timezone || 'Asia/Shanghai',
      name: workflow.name,
      interval_minutes: workflow.interval_minutes,
      max_runs: workflow.max_runs,
      budget_yuan: workflow.budget_cents / 100,
      execution_authorized: false,
    })
    editorError.value = ''
    editorOpen.value = true
  }
  async function selectReport(id: string | null) {
    reportId.value = id
    sourceTaskId.value = null
    selectedPlan.value = null
    selectedRelated.value = undefined
    form.version_policy = 'pinned'
    form.rolling_enabled = false
    selectedReport.value = null
    const serial = ++sourceSerial
    if (!id) {
      sourceLoading.value = false
      return
    }
    sourceLoading.value = true
    editorError.value = ''
    try {
      const report = await getReport(id)
      const task = await getWorkflowSource(report.task_id)
      if (serial !== sourceSerial) return
      if (
        report.status !== 'published' ||
        task.status !== 'succeeded' ||
        task.review_mode !== 'dual' ||
        !task.plan ||
        task.approved_revision !== task.plan_revision ||
        task.result?.report_id !== report.id
      )
        throw new Error('请选择当前任务已成功发布的双Agent报告；旧修订或未确认计划不能作为模板')
      selectedPlan.value = task.plan
      selectedRelated.value = task.related_inputs
      selectedReport.value = report
      sourceTaskId.value = task.id
      if (!form.name.trim()) form.name = report.title.slice(0, 120)
    } catch (reason) {
      if (serial === sourceSerial) editorError.value = reasonText(reason, '来源报告核验失败')
    } finally {
      if (serial === sourceSerial) sourceLoading.value = false
    }
  }
  async function save() {
    if (editorBusy.value) return
    const interval = form.interval_minutes,
      maxRuns = form.max_runs,
      budget = form.budget_yuan
    if (
      !form.name.trim() ||
      interval === null ||
      !Number.isInteger(interval) ||
      interval < 15 ||
      interval > 43200 ||
      maxRuns === null ||
      !Number.isInteger(maxRuns) ||
      maxRuns < 1 ||
      maxRuns > 1000 ||
      budget === null ||
      budget < 0 ||
      budget > 1000 ||
      !Number.isFinite(budget)
    ) {
      editorError.value = '请填写名称、15–43200分钟间隔、1–1000次上限及有效单次预算'
      return
    }
    if (!editing.value && !sourceTaskId.value) {
      editorError.value = '请先选择并核验来源报告'
      return
    }
    if (form.version_policy === 'latest_ready' && !canUseLatest.value) {
      editorError.value = '最新版本仅适用于没有关联数据的通用分析或滚动销售对比计划'
      return
    }
    if (form.version_policy === 'refresh_source' && !canRequestRefresh.value) {
      editorError.value = '刷新数据库仅适用于没有关联数据的通用分析或销售对比计划'
      return
    }
    if (
      form.rolling_enabled &&
      (!canRoll.value ||
        form.rolling_count === null ||
        !Number.isInteger(form.rolling_count) ||
        form.rolling_count < 1 ||
        form.rolling_count > 24)
    ) {
      editorError.value = '滚动期间仅适用于没有关联数据的销售对比，数量须为1至24'
      return
    }
    editorBusy.value = true
    editorError.value = ''
    try {
      const body = {
        version_policy: form.version_policy,
        rolling_period: form.rolling_enabled
          ? { unit: form.rolling_unit, count: form.rolling_count!, timezone: form.rolling_timezone }
          : null,
        name: form.name.trim(),
        interval_minutes: interval,
        max_runs: maxRuns,
        budget_cents: Math.round(budget * 100),
      }
      if (editing.value) await updateWorkflow(editing.value.id, body)
      else
        await createWorkflow({
          ...body,
          source_task_id: sourceTaskId.value!,
          execution_authorized: form.execution_authorized,
        })
      editorOpen.value = false
      notice.value = editing.value
        ? '工作流已保存并暂停，请重新授权后启用。'
        : form.execution_authorized
          ? '工作流已保存并授权，将按计划创建分析任务。'
          : '工作流已保存为暂停状态。'
      await load()
    } catch (reason) {
      editorError.value = reasonText(reason, '工作流保存失败')
    } finally {
      editorBusy.value = false
    }
  }
  function openAction(kind: Action, workflow: Workflow) {
    action.value = { kind, workflow }
    actionAuthorized.value = false
    actionError.value = ''
    actionKey = pendingKeys.get(workflow.id) || crypto.randomUUID()
  }
  async function confirmAction() {
    const selected = action.value
    if (!selected || actionBusy.value) return
    if ((selected.kind === 'resume' || selected.kind === 'run') && !actionAuthorized.value) {
      actionError.value = '请明确同意本次执行授权'
      return
    }
    actionBusy.value = true
    actionError.value = ''
    try {
      if (selected.kind === 'run') {
        pendingKeys.set(selected.workflow.id, actionKey)
        await runWorkflow(selected.workflow.id, actionKey)
        pendingKeys.delete(selected.workflow.id)
      } else if (selected.kind === 'pause') await pauseWorkflow(selected.workflow.id)
      else if (selected.kind === 'resume') await resumeWorkflow(selected.workflow.id)
      else await archiveWorkflow(selected.workflow.id)
      notice.value =
        selected.kind === 'run'
          ? '运行请求已接受，等待创建任务；请在运行历史中核对任务状态。'
          : selected.kind === 'resume'
            ? '已授权启用，将按计划创建分析任务。'
            : selected.kind === 'pause'
              ? '已暂停未来排程，已接受的运行不取消。'
              : '已归档，已接受的运行与历史记录保留。'
      action.value = null
      await load()
    } catch (reason) {
      actionError.value = reasonText(
        reason,
        '操作未能确认，请核对历史后重试；重试同一次立即运行不会重复计次',
      )
    } finally {
      actionBusy.value = false
    }
  }
  async function loadHistory(page = historyPage.value) {
    const selected = historyWorkflow.value
    if (!selected) return
    const serial = ++historySerial
    historyPage.value = page
    historyLoading.value = true
    historyError.value = ''
    history.value = []
    try {
      const rows = await listWorkflowRuns(selected.id, page)
      if (serial === historySerial) history.value = rows
    } catch (reason) {
      if (serial === historySerial) historyError.value = reasonText(reason, '运行历史加载失败')
    } finally {
      if (serial === historySerial) historyLoading.value = false
    }
  }
  function openHistory(workflow: Workflow) {
    historyWorkflow.value = workflow
    historyOpen.value = true
    void loadHistory(1)
  }
  onMounted(load)
  onBeforeUnmount(() => {
    listSerial++
    reportSerial++
    sourceSerial++
    historySerial++
  })
  return {
    items,
    loading,
    error,
    notice,
    load,
    editorOpen,
    editing,
    editorBusy,
    editorError,
    form,
    openCreate,
    openEdit,
    reports,
    reportSearch,
    reportPage,
    reportTotal,
    reportsLoading,
    reportId,
    selectedReport,
    canUseLatest,
    canRoll,
    canRefresh,
    canRequestRefresh,
    sourceRecipe,
    sourceTaskId,
    sourceLoading,
    loadReports,
    selectReport,
    save,
    action,
    actionAuthorized,
    actionBusy,
    actionError,
    openAction,
    confirmAction,
    historyOpen,
    historyWorkflow,
    history,
    historyPage,
    historyLoading,
    historyError,
    openHistory,
    loadHistory,
  }
}
