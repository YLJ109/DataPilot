<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useSessionStore } from '@/modules/identity/session'
import {
  NAlert,
  NButton,
  NDrawer,
  NDrawerContent,
  NInput,
  NModal,
  NPagination,
  NTag,
} from 'naive-ui'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import AppIcon from '@/shared/ui/AppIcon.vue'
import AppModal from '@/shared/ui/AppModal.vue'
import SearchField from '@/shared/ui/SearchField.vue'
import { getVersion } from '@/modules/datasets/api'
import DataUploadButton from '@/modules/datasets/DataUploadButton.vue'
import { taskFailure } from './taskFailure'
import { taskCalculation } from './taskCalculation'
import AnalyticsResult from '@/modules/reports/AnalyticsResult.vue'
import TaskRunDetails from '@/modules/runs/TaskRunDetails.vue'
import {
  deleteConversation,
  type Task,
  loadExampleData,
  type ExampleData,
  approveTask,
  cancelTask,
  createTask,
  phaseLabel,
  retryTask,
  savePlan,
  sendMessage,
  statusLabel,
} from './api'
import { useAnalysis } from './useAnalysis'
import AnalysisExamples from './AnalysisExamples.vue'
import PlanEditor from './PlanEditor.vue'
import AnalyticsPlanEditor from './AnalyticsPlanEditor.vue'
import QueryPlanEditor from './QueryPlanEditor.vue'
import PlanSummary from './PlanSummary.vue'
import AgentConversation from './AgentConversation.vue'
import AnalysisContextDialog from './AnalysisContextDialog.vue'
import { useAnalysisContextStore } from './contextStore'
import { submitOnEnter } from './submitOnEnter'
import './analysis.css'

const route = useRoute()
const router = useRouter()
const examplesOpen = ref(false)
const session = useSessionStore()
const ownerAtMount = session.user?.id
const {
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
  refreshList,
  refreshTask,
  action,
  search,
  applySearch,
} = useAnalysis()
const question = ref('')
const examples = ref<ExampleData | null>(null),
  examplesLoading = ref(false),
  examplesError = ref(''),
  examplesNotice = ref('')
let examplesRequest = 0
function exampleContext(
  dataset: string,
  version: string,
  related: { dataset_id: string; version_id: string }[] = [],
) {
  const primary = examples.value?.datasets.find(
    (item) => item.id === dataset && item.version_id === version && item.status === 'ready',
  )
  if (
    !primary ||
    !related.every((input) =>
      examples.value?.datasets.some(
        (item) =>
          item.id === input.dataset_id &&
          item.version_id === input.version_id &&
          item.status === 'ready',
      ),
    )
  )
    return null
  return {
    dataset_id: dataset,
    dataset_version_id: version,
    knowledge_version_ids: [],
    related_inputs: related.map((item) => ({ ...item })),
    label: primary.name,
  }
}
async function loadExamples() {
  if (examplesLoading.value) return
  const serial = ++examplesRequest,
    owner = session.user?.id,
    previous = context.value
  examplesLoading.value = true
  examplesError.value = ''
  examplesNotice.value = ''
  try {
    const result = await loadExampleData()
    if (!alive || serial !== examplesRequest || owner !== session.user?.id) return
    examples.value = result
    const primary = exampleContext(result.primary_dataset_id, result.primary_version_id)
    if (!primary) {
      examplesError.value = '示例资料尚未准备完成，请稍后重试。'
      return
    }
    if (route.params.id) {
      examplesNotice.value = '合成资料已载入。点击示例问题会打开新对话，不改变当前任务。'
    } else if (context.value === previous) {
      contextRequest++
      context.value = primary
      examplesNotice.value = '已切换到合成示例数据。点击示例问题只填写输入框，不会自动发送。'
    } else examplesNotice.value = '示例资料已载入，保留当前选择。点击示例问题可切换到对应数据。'
  } catch (reason) {
    if (alive && serial === examplesRequest)
      examplesError.value = reason instanceof Error ? reason.message : '示例资料载入失败，请重试。'
  } finally {
    if (alive && serial === examplesRequest) examplesLoading.value = false
  }
}
async function chooseExample(item: ExampleData['questions'][number]) {
  const selected = exampleContext(item.dataset_id, item.version_id, item.related_inputs || [])
  if (!selected) {
    examplesError.value = '此示例的数据尚不可用，请重新载入。'
    return
  }
  if (route.params.id) await router.push('/analysis')
  if (!alive) return
  examplesOpen.value = false
  contextRequest++
  context.value = selected
  question.value = item.question
  examplesError.value = ''
  examplesNotice.value = '已填写示例问题，请确认内容后自行发送。'
}

const { context } = storeToRefs(useAnalysisContextStore())
watch(
  () => session.user?.id,
  () => {
    examplesRequest++
    examples.value = null
    examplesLoading.value = false
    examplesError.value = ''
    examplesNotice.value = ''
  },
)
const contextOpen = ref(false)
const planOpen = ref(false)
const runOpen = ref(false)
const failure = computed(() => taskFailure(task.value))
const completedCalculation = computed(() => taskCalculation(task.value))
const historyOpen = ref(false)
const removing = ref<Task | null>(null)
const deleting = ref(false)
const deleteError = ref('')

function askDelete(item: Task) {
  deleteError.value = ''
  removing.value = item
}
async function confirmDelete() {
  const item = removing.value
  if (!item || deleting.value) return false
  deleting.value = true
  try {
    await deleteConversation(item.id)
    removing.value = null
    if (route.params.id === item.id) await router.replace('/analysis')
    if (tasks.value.length === 1 && page.value > 1) page.value--
    else await refreshList()
  } catch (reason) {
    deleteError.value = reason instanceof Error ? reason.message : '删除失败，请重试'
    return false
  } finally {
    deleting.value = false
  }
}
const cancelOpen = ref(false)
const planDirty = ref(false)
const planKey = ref(0)
const editingPlan = ref(false)
const columns = ref<string[]>([])
const relatedColumns = ref<Record<string, string[]>>({})
let key = crypto.randomUUID()
let versionRequest = 0
let alive = true
let contextRequest = 0
onBeforeUnmount(() => {
  alive = false
  versionRequest++
  contextRequest++
  examplesRequest++
})
const terminal = computed(
  () => task.value && ['succeeded', 'failed', 'cancelled'].includes(task.value.status),
)
const canEditPlan = computed(
  () =>
    !!task.value && ['awaiting_approval', 'awaiting_input', 'failed'].includes(task.value.status),
)
watch(
  [question, context],
  () => {
    key = crypto.randomUUID()
  },
  { deep: true },
)
watch(
  () => route.params.id,
  () => {
    historyOpen.value = false
    planOpen.value = false
    runOpen.value = false
    planDirty.value = false
    editingPlan.value = false
  },
)
watch(
  () => [route.query.dataset, route.query.version, route.params.id],
  async ([dataset, version]) => {
    const serial = ++contextRequest
    const owner = session.user?.id
    if (route.params.id || typeof dataset !== 'string' || typeof version !== 'string') return
    context.value = null
    try {
      const detail = await getVersion(dataset, version)
      if (!alive || serial !== contextRequest || owner !== session.user?.id) return
      if (detail.status !== 'ready') {
        error.value = '这份数据还在准备中，请解析完成后再提问。'
        return
      }
      context.value = {
        dataset_id: dataset,
        dataset_version_id: version,
        knowledge_version_ids: [],
        related_inputs: [],
        label: typeof route.query.name === 'string' ? route.query.name : '已选数据',
      }
    } catch (reason) {
      if (alive && serial === contextRequest)
        error.value = reason instanceof Error ? reason.message : '无法读取所选数据'
    }
  },
  { immediate: true },
)
let rememberedBinding = ''
watch(task, (current) => {
  if (!current) {
    rememberedBinding = ''
    return
  }
  if (session.user?.id !== ownerAtMount) return
  const binding = JSON.stringify([
    current.id,
    current.dataset_id,
    current.dataset_version_id,
    current.source_id,
    current.knowledge_version_ids,
    current.related_inputs,
    current.budget_cents,
  ])
  if (binding === rememberedBinding) return
  rememberedBinding = binding
  if (!current.dataset_version_id && !current.source_id) {
    context.value = null
    return
  }
  const label =
    context.value?.dataset_id === current.dataset_id &&
    context.value.dataset_version_id === current.dataset_version_id
      ? context.value.label
      : '当前对话的数据'
  context.value = {
    dataset_id: current.dataset_id,
    ...(current.dataset_version_id
      ? { dataset_version_id: current.dataset_version_id }
      : { source_id: current.source_id! }),
    knowledge_version_ids: [...current.knowledge_version_ids],
    related_inputs: [...current.related_inputs],
    budget_cents: current.budget_cents,
    label,
  }
})
watch(planOpen, () => {
  editingPlan.value = false
})
watch(planOpen, async (open) => {
  const current = task.value
  if (
    !open ||
    !current ||
    !current.dataset_version_id ||
    current.plan?.analysis_kind === 'source_query'
  )
    return
  const serial = ++versionRequest
  columns.value = []
  relatedColumns.value = {}
  try {
    const primary = await getVersion(current.dataset_id, current.dataset_version_id)
    const related = await Promise.all(
      current.related_inputs.map(
        async (item) =>
          [
            item.version_id,
            (await getVersion(item.dataset_id, item.version_id)).profile?.columns || [],
          ] as const,
      ),
    )
    if (alive && serial === versionRequest && task.value?.id === current.id) {
      columns.value = primary.profile?.columns || []
      relatedColumns.value = Object.fromEntries(related)
    }
  } catch (reason) {
    if (alive && serial === versionRequest)
      error.value = reason instanceof Error ? reason.message : '字段加载失败'
  }
})
async function submit() {
  if (busy.value || !context.value || !question.value.trim()) return
  const inputs = context.value
  const result = await action(() =>
    createTask(
      {
        dataset_id: inputs.dataset_id,
        dataset_version_id: inputs.dataset_version_id,
        source_id: inputs.source_id,
        knowledge_version_ids: inputs.knowledge_version_ids,
        related_inputs: inputs.related_inputs,
        budget_cents: inputs.budget_cents,
        question: question.value,
      },
      key,
    ),
  )
  if (result) question.value = ''
}
async function send(content: string, clientId: string) {
  const current = task.value
  return current
    ? !!(await action(() => sendMessage(current.id, current.plan_revision, content, clientId)))
    : false
}
async function approve() {
  const current = task.value
  if (current && (await action(() => approveTask(current.id, current.plan_revision))))
    planOpen.value = false
}
async function save(plan: Parameters<typeof savePlan>[2]) {
  const current = task.value
  if (current && (await action(() => savePlan(current.id, current.plan_revision, plan)))) {
    planDirty.value = false
    editingPlan.value = false
  }
}
function discardPlan() {
  planDirty.value = false
  planKey.value++
  planOpen.value = false
}
async function cancel() {
  const current = task.value
  if (current && (await action(() => cancelTask(current.id)))) cancelOpen.value = false
  return false
}
</script>

<template>
  <WorkspaceLayout
    class="chat-layout"
    section="智能体对话"
    section-icon="chat"
    section-path="/analysis"
    fill
  >
    <template #actions
      ><NButton @click="examplesOpen = true">示例体验</NButton
      ><NButton class="mobile-history-button" @click="historyOpen = true"
        >对话历史</NButton
      ></template
    >
    <div class="analysis-workspace">
      <aside class="analysis-history">
        <div class="history-heading">
          <RouterLink class="new-analysis" to="/analysis"><AppIcon name="plus" />新对话</RouterLink
          ><NButton quaternary circle aria-label="刷新对话列表" @click="refreshList"
            ><AppIcon name="refresh"
          /></NButton>
        </div>
        <SearchField v-model="search" label="搜索对话" @search="applySearch" />
        <nav aria-label="对话历史">
          <div class="history-row" v-for="item in tasks" :key="item.id">
            <RouterLink
              :to="`/analysis/${item.id}`"
              class="task-item"
              :class="{ selected: route.params.id === item.id }"
              ><span>{{ item.question.split('\n用户追问：')[0] }}</span
              ><small>{{ statusLabel[item.status] }}</small></RouterLink
            >
            <NButton
              quaternary
              circle
              size="small"
              :aria-label="'删除对话 ' + item.question"
              title="删除对话"
              :disabled="busy || deleting"
              @click="askDelete(item)"
              ><AppIcon name="trash"
            /></NButton>
          </div>
        </nav>
        <p v-if="!tasks.length" class="empty-state">暂无对话</p>
        <NPagination
          v-if="total > 20"
          v-model:page="page"
          :item-count="total"
          :page-size="20"
          simple
        />
      </aside>
      <section class="analysis-content" aria-label="分析内容">
        <NAlert
          v-if="serviceState !== 'online'"
          :type="serviceState === 'checking' ? 'info' : 'warning'"
          role="status"
        >
          <template v-if="serviceState === 'offline'"
            >智能体服务暂不可用，已提交的请求会保留，恢复后继续处理。</template
          >
          <template v-else-if="serviceState === 'unknown'"
            >暂时无法确认智能体服务状态，已提交的请求会保留。<NButton
              size="small"
              text
              @click="refreshServiceStatus"
              >重试</NButton
            ></template
          >
          <template v-else>正在确认智能体服务状态…</template>
        </NAlert>
        <NAlert v-if="error" type="error" role="alert" closable @close="error = ''">{{
          error
        }}</NAlert>
        <NAlert v-if="disconnected" type="warning">连接已断开，正在刷新任务状态。</NAlert>
        <template v-if="!route.params.id">
          <div class="chat-welcome">
            <AppIcon name="sparkle" /><strong>开始一次数据分析</strong>
            <p>选一份数据，直接说你想了解什么。后续追问会沿用当前数据。</p>
            <AnalysisExamples
              :examples="examples"
              :examples-loading="examplesLoading"
              :examples-error="examplesError"
              :examples-notice="examplesNotice"
              :busy="busy"
              :has-context="!!context"
              @load="loadExamples"
              @choose="chooseExample"
            />
          </div>
          <form class="new-conversation-composer" @submit.prevent="submit">
            <NInput
              v-model:value="question"
              type="textarea"
              @keydown="submitOnEnter($event, submit)"
              :input-props="{ 'aria-label': '分析问题' }"
              :autosize="{ minRows: 3, maxRows: 8 }"
              maxlength="2000"
              placeholder="例如：比较第二、三季度销售额，找出变化最大的区域。"
            />
            <div class="composer-actions">
              <DataUploadButton secondary size="small" />
              <NButton @click="contextOpen = true"
                ><template #icon><AppIcon name="database" /></template
                >{{ context ? `当前数据：${context.label}` : '选择数据' }}</NButton
              ><span class="grow" /><NButton
                type="primary"
                attr-type="submit"
                :loading="busy"
                :disabled="!context || !question.trim() || busy"
                >发送</NButton
              >
            </div>
          </form>
        </template>
        <p v-else-if="loading" role="status" class="empty-state">正在加载对话…</p>
        <template v-else-if="task">
          <div class="chat-toolbar">
            <NTag size="small">{{ statusLabel[task.status] }}</NTag
            ><span class="chat-phase">{{ phaseLabel[task.phase] || task.phase }}</span
            ><span class="grow" /><NButton v-if="task.plan" size="small" @click="planOpen = true"
              >分析计划</NButton
            ><NButton size="small" @click="runOpen = true">运行详情</NButton
            ><NButton
              v-if="!terminal && task.status !== 'cancelling'"
              size="small"
              quaternary
              @click="cancelOpen = true"
              >取消</NButton
            ><NButton
              v-if="task.status === 'failed'"
              size="small"
              :loading="busy"
              @click="action(() => retryTask(task!.id))"
              >重试</NButton
            >
          </div>
          <AgentConversation :task="task" :busy="busy" :send="send">
            <template #plan>
              <template v-if="task.plan">
                <p>
                  <strong>{{
                    task.status === 'awaiting_approval'
                      ? '我准备按以下内容分析，请确认后开始。'
                      : '本轮分析使用以下计划。'
                  }}</strong>
                </p>
                <PlanSummary :plan="task.plan" />
                <div class="chat-plan-actions">
                  <NButton size="small" @click="planOpen = true">{{
                    task.status !== 'awaiting_approval'
                      ? '查看计划'
                      : task.plan.analysis_kind === 'source_query'
                        ? '查看并确认查询'
                        : '查看或调整'
                  }}</NButton>
                  <NButton
                    v-if="
                      task.status === 'awaiting_approval' &&
                      task.plan.analysis_kind !== 'source_query'
                    "
                    type="primary"
                    size="small"
                    :loading="busy"
                    :disabled="planDirty"
                    @click="approve"
                    >开始分析</NButton
                  >
                </div>
              </template>
            </template>
            <template v-if="completedCalculation" #calculation>
              <p><strong>已完成的计算（分析结论尚未确认）</strong></p>
              <AnalyticsResult :result="completedCalculation" />
            </template>
            <template v-if="failure" #failure>
              <p>
                <strong>{{ failure.summary }}</strong>
              </p>
              <ul v-if="failure.issues.length" class="failure-issues">
                <li v-for="issue in failure.issues" :key="issue">{{ issue }}</li>
              </ul>
              <p>{{ failure.guidance }}</p>
              <NButton size="small" @click="runOpen = true">查看失败详情</NButton>
            </template>
          </AgentConversation>
        </template>
      </section>
    </div>
    <AnalysisContextDialog
      :key="session.user?.id || 'anonymous'"
      v-model:show="contextOpen"
      :initial="context"
      @confirm="context = $event"
    />
    <AppModal
      :show="planOpen"
      title="分析计划"
      :width="editingPlan ? 900 : 720"
      :busy="busy || planDirty"
      @update:show="planOpen = $event"
    >
      <NAlert v-if="error" type="error">{{ error }}</NAlert>
      <template v-if="task?.plan && !editingPlan">
        <PlanSummary :plan="task.plan" />
        <NButton v-if="canEditPlan" secondary @click="editingPlan = true">调整分析内容</NButton>
        <p v-if="task.status === 'awaiting_approval'" class="muted">
          确认后使用当前数据执行，原始数据不会被修改。
        </p>
      </template>
      <QueryPlanEditor
        v-if="editingPlan && task?.plan?.analysis_kind === 'source_query' && canEditPlan"
        :key="`${task.id}-${planKey}`"
        :plan="task.plan"
        :busy="busy"
        @dirty="planDirty = $event"
        @save="save"
      />
      <AnalyticsPlanEditor
        v-else-if="editingPlan && task?.plan?.analysis_kind === 'analytics' && canEditPlan"
        :key="`${task.id}-${planKey}`"
        :plan="task.plan"
        :columns="columns"
        :busy="busy"
        @dirty="planDirty = $event"
        @save="save"
      />
      <PlanEditor
        v-else-if="
          task?.plan &&
          editingPlan &&
          task.plan.analysis_kind !== 'analytics' &&
          task.plan.analysis_kind !== 'source_query' &&
          canEditPlan
        "
        :key="`${task.id}-${planKey}`"
        :plan="task.plan"
        :columns="columns"
        :related-columns="relatedColumns"
        :busy="busy"
        @dirty="planDirty = $event"
        @save="save"
      />
      <template #footer
        ><span v-if="planDirty" class="modal-hint">修改尚未保存</span><span class="grow" /><NButton
          v-if="planDirty"
          :disabled="busy"
          @click="discardPlan"
          >放弃修改</NButton
        ><NButton v-else @click="planOpen = false">关闭</NButton
        ><NButton
          v-if="task?.status === 'awaiting_approval'"
          type="primary"
          :loading="busy"
          :disabled="planDirty"
          @click="approve"
          >{{ task?.plan?.analysis_kind === 'source_query' ? '确认只读查询' : '开始分析' }}</NButton
        ></template
      >
    </AppModal>
    <NDrawer v-model:show="runOpen" width="min(760px, 100vw)"
      ><NDrawerContent title="运行详情" closable
        ><TaskRunDetails v-if="task" :task="task" /><template #footer
          ><RouterLink
            v-if="task"
            :to="{ path: `/runs/${task.id}`, query: { source: 'analysis', sourceId: task.id } }"
            >打开完整运行记录</RouterLink
          ><NButton :loading="busy" @click="refreshTask">刷新</NButton></template
        ></NDrawerContent
      ></NDrawer
    >
    <NDrawer v-model:show="historyOpen" placement="left" width="min(320px, 100vw)"
      ><NDrawerContent title="对话历史" closable
        ><RouterLink class="new-analysis" to="/analysis" @click="historyOpen = false"
          >新对话</RouterLink
        ><SearchField v-model="search" label="搜索对话" @search="applySearch" />
        <div class="history-row" v-for="item in tasks" :key="item.id">
          <RouterLink :to="`/analysis/${item.id}`" class="task-item" @click="historyOpen = false"
            ><span>{{ item.question.split('\n用户追问：')[0] }}</span
            ><small>{{ statusLabel[item.status] }}</small></RouterLink
          >
          <NButton
            quaternary
            circle
            size="small"
            :aria-label="'删除对话 ' + item.question"
            title="删除对话"
            :disabled="busy || deleting"
            @click="askDelete(item)"
            ><AppIcon name="trash"
          /></NButton>
        </div>
        <NPagination
          v-if="total > 20"
          v-model:page="page"
          :item-count="total"
          :page-size="20"
          simple /></NDrawerContent
    ></NDrawer>
    <NDrawer v-model:show="examplesOpen" width="min(860px, 100vw)"
      ><NDrawerContent title="合成示例体验" closable
        ><AnalysisExamples
          :examples="examples"
          :examples-loading="examplesLoading"
          :examples-error="examplesError"
          :examples-notice="examplesNotice"
          :busy="busy"
          :has-context="!route.params.id && !!context"
          @load="loadExamples"
          @choose="chooseExample" /></NDrawerContent
    ></NDrawer>
    <NModal
      :show="!!removing"
      preset="dialog"
      title="删除这条对话？"
      positive-text="删除"
      negative-text="取消"
      :loading="deleting"
      :positive-button-props="{ type: 'error' }"
      @update:show="
        (visible) => {
          if (!visible && !deleting) removing = null
        }
      "
      @positive-click="confirmDelete"
      @negative-click="removing = null"
    >
      <p>{{ removing?.question.slice(0, 80) }}</p>
      <p>从对话历史中移除，保留运行记录和报告。正在执行的任务会继续运行。</p>
      <NAlert v-if="deleteError" type="error">{{ deleteError }}</NAlert>
    </NModal>
    <NModal
      v-model:show="cancelOpen"
      preset="dialog"
      title="取消当前任务？"
      positive-text="取消任务"
      negative-text="继续等待"
      :loading="busy"
      @positive-click="cancel"
      >已完成的消息和报告会保留。</NModal
    >
  </WorkspaceLayout>
</template>
