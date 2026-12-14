<script setup lang="ts">
import { saveBlob } from '@/shared/download'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  NAlert,
  NCheckbox,
  NButton,
  NInput,
  NPagination,
  NSelect,
  NDrawer,
  NDrawerContent,
  NCollapse,
  NCollapseItem,
} from 'naive-ui'
import { parseExpectedResults, parseSuiteInput } from './caseInput'
import { ApiError } from '@/shared/errors'
import AppModal from '@/shared/ui/AppModal.vue'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import { getTask, listTasks, statusLabel, type Task } from '@/modules/analysis/api'
import {
  createSuite,
  readSuite,
  type EvaluationCase,
  getEvaluation,
  listEvaluations,
  listSuites,
  startEvaluation,
  type EvaluationResult,
  type Suite,
} from './api'

const route = useRoute()
const router = useRouter()
const suites = ref<Suite[]>([])
const result = ref<EvaluationResult | null>(null)
const page = ref(1)
const total = ref(0)
const error = ref('')
const busy = ref(false)
const loading = ref(false)
const showHistory = ref(false)
const historyLoading = ref(false)
const scoreOpen = ref<EvaluationResult['scores'][number] | null>(null)
const showCreate = ref(false)
const showRun = ref(false)
const selected = ref<Suite | null>(null)
const name = ref('')
const taskId = ref<string | null>(null)
const availableTasks = ref<Task[]>([])
const baseline = ref('')
const comparison = ref('')
const expectedResultText = ref('{}')
const expectedErrorCode = ref('')
const expectedErrorMessage = ref('')
const selectedAnalytics = computed(
  () =>
    availableTasks.value.find((t) => t.id === taskId.value)?.plan?.analysis_kind === 'analytics',
)
const manualReady = computed(
  () =>
    !!taskId.value &&
    (selectedAnalytics.value
      ? !!expectedErrorCode.value.trim() || expectedResultText.value.trim() !== '{}'
      : !!expectedErrorCode.value.trim() || (!!baseline.value && !!comparison.value)),
)
const pairedQuality = computed(() => result.value?.collaboration?.paired_quality)
const qualityPairs = computed(() =>
  pairedQuality.value
    ? (pairedQuality.value.quality_pairs ??
      Math.max(
        0,
        pairedQuality.value.completed_pairs -
          pairedQuality.value.infrastructure_pairs -
          (pairedQuality.value.cancelled_pairs || 0),
      ))
    : 0,
)
const compareRag = ref(false)
const draftCases = ref<EvaluationCase[]>([])
const minCitations = ref('0')
const forbiddenClaims = ref('')
const suiteFileInput = ref<HTMLInputElement | null>(null)
function measured(value: number | null, unit = '', signed = false) {
  if (value === null || !Number.isFinite(value)) return '未记录'
  return `${signed && value > 0 ? '+' : ''}${value.toFixed(1)}${unit}`
}
let taskSearch = 0
async function findTasks(query = '') {
  const serial = ++taskSearch
  try {
    const response = await listTasks(1, undefined, query)
    if (serial === taskSearch) {
      const options = new Map(
        availableTasks.value
          .filter((item) => item.id === taskId.value)
          .map((item) => [item.id, item]),
      )
      for (const item of response.items)
        if (item.plan && item.plan.analysis_kind !== 'source_query' && item.dataset_version_id)
          options.set(item.id, item)
      availableTasks.value = [...options.values()]
    }
  } catch (reason) {
    if (serial === taskSearch)
      error.value = reason instanceof Error ? reason.message : '任务搜索失败'
  }
}
const history = ref<{ id: string; created_at: string }[]>([])
let serial = 0
let requestKey = crypto.randomUUID()
async function load() {
  const current = ++serial
  error.value = ''
  loading.value = true
  try {
    if (route.params.id) {
      const response = await getEvaluation(String(route.params.id))
      if (current === serial) result.value = response
    } else {
      result.value = null
      const response = await listSuites(page.value)
      if (current === serial) {
        suites.value = response.items
        total.value = response.total
      }
    }
  } catch (reason) {
    if (current === serial) error.value = reason instanceof Error ? reason.message : '评测加载失败'
  } finally {
    if (current === serial) loading.value = false
  }
}
async function openCreate() {
  error.value = ''
  try {
    await findTasks()
    draftCases.value = []
    name.value = ''
    taskId.value = null
    baseline.value = ''
    comparison.value = ''
    expectedResultText.value = '{}'
    expectedErrorCode.value = ''
    expectedErrorMessage.value = ''
    compareRag.value = false
    minCitations.value = '0'
    forbiddenClaims.value = ''
    showCreate.value = true
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '任务加载失败'
  }
}
async function addCase() {
  if (!taskId.value || busy.value) return
  busy.value = true
  try {
    const task = await getTask(taskId.value)
    if (!task.plan || !task.dataset_version_id) throw new Error('任务缺少已冻结数据或确认计划')
    if (task.plan.analysis_kind === 'source_query')
      throw new Error('请先完成数据库查询并确认冻结快照的分析计划')
    const analytics = task.plan.analysis_kind === 'analytics'
    if (analytics && task.related_inputs.length)
      throw new Error('通用分析仅使用主表，请先选择没有关联数据的通用计划')
    const results = analytics ? parseExpectedResults(expectedResultText.value) : undefined
    if (analytics && !Object.keys(results || {}).length && !expectedErrorCode.value.trim())
      throw new Error('通用分析需要至少一项标准结果或预期拒绝代码')
    const citations = Number(minCitations.value)
    if (!Number.isInteger(citations) || citations < 0 || citations > 10)
      throw new Error('最低有效引用数须为 0 至 10 的整数')
    if (draftCases.value.length >= 60) throw new Error('每个题集最多60题')
    for (const value of analytics || expectedErrorCode.value.trim()
      ? []
      : [baseline.value, comparison.value]) {
      if (value !== '不适用' && !/^[+-]?\d+(\.\d{1,8})?$/.test(value.trim()))
        throw new Error('标准值应为数字或“不适用”')
    }
    draftCases.value.push({
      question: task.question,
      dataset_id: task.dataset_id,
      dataset_version_id: task.dataset_version_id,
      knowledge_version_ids: task.knowledge_version_ids,
      related_inputs: analytics ? [] : task.related_inputs,
      plan: task.plan,
      compare_rag: compareRag.value,
      expected_baseline:
        analytics || expectedErrorCode.value.trim() || baseline.value === '不适用'
          ? null
          : baseline.value.trim(),
      expected_comparison:
        analytics || expectedErrorCode.value.trim() || comparison.value === '不适用'
          ? null
          : comparison.value.trim(),
      ...(analytics ? { expected_results: results } : {}),
      ...(expectedErrorCode.value.trim()
        ? {
            expected_error_code: expectedErrorCode.value.trim(),
            ...(expectedErrorMessage.value
              ? { expected_error_message: expectedErrorMessage.value }
              : {}),
          }
        : {}),
      min_cited_sources: Number(minCitations.value),
      forbidden_claims: forbiddenClaims.value
        .split(/[,，]/)
        .map((value) => value.trim())
        .filter(Boolean),
    })
    return true
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '题集创建失败'
  } finally {
    busy.value = false
  }
}
async function save() {
  if (busy.value) return
  if (!draftCases.value.length && !(await addCase())) return
  busy.value = true
  error.value = ''
  try {
    await createSuite(name.value, draftCases.value)
    showCreate.value = false
    await load()
  } catch (reason) {
    error.value =
      reason instanceof ApiError && reason.status === 422 && reason.code === 'http_error'
        ? '题集未通过服务端校验，请核对分析参数、标准结果与版本。'
        : reason instanceof Error
          ? reason.message
          : '题集保存失败'
  } finally {
    busy.value = false
  }
}
async function importCases(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    if (file.size > 1024 * 1024) throw new Error('题集文件最大1MiB')
    const data = parseSuiteInput(JSON.parse(await file.text()))
    error.value = ''
    name.value = data.name
    draftCases.value = data.cases
  } catch (reason) {
    error.value =
      reason instanceof SyntaxError
        ? '题集 JSON 格式无效，请检查文件内容。'
        : reason instanceof Error
          ? reason.message
          : '文件内容无效'
  } finally {
    ;(event.target as HTMLInputElement).value = ''
  }
}
async function exportSuite(suite: Suite) {
  try {
    const data = await readSuite(suite.id)
    saveBlob(
      new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
      `suite-${suite.id}.json`,
    )
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '题集导出失败'
  }
}
async function openRun(suite: Suite) {
  selected.value = suite
  requestKey = crypto.randomUUID()
  showRun.value = true
}
async function openHistory(suite: Suite) {
  error.value = ''
  selected.value = suite
  showHistory.value = true
  history.value = []
  historyLoading.value = true
  try {
    const response = await listEvaluations(suite.id)
    if (selected.value?.id === suite.id) history.value = response
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '历史加载失败'
  } finally {
    if (selected.value?.id === suite.id) historyLoading.value = false
  }
}
async function run() {
  if (!selected.value || busy.value) return
  busy.value = true
  try {
    const response = await startEvaluation(selected.value.id, requestKey)
    showRun.value = false
    await router.push(`/evaluations/${response.id}`)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '评测启动失败'
  } finally {
    busy.value = false
  }
}
async function resumeRun() {
  if (!result.value || busy.value) return
  busy.value = true
  try {
    await startEvaluation(result.value.suite_id, result.value.request_key)
    await load()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '继续创建失败'
  } finally {
    busy.value = false
  }
}
watch([() => route.params.id, page], load, { immediate: true })
onBeforeUnmount(() => {
  serial++
  taskSearch++
})
</script>
<template>
  <WorkspaceLayout section="评测中心" section-icon="clipboard" section-path="/evaluations">
    <template v-if="!route.params.id" #actions
      ><NButton type="primary" @click="openCreate">新建题集</NButton></template
    >
    <div class="workspace-page">
      <div class="page-toolbar">
        <RouterLink v-if="route.params.id" to="/evaluations">← 题集列表</RouterLink
        ><span v-else class="muted">{{ total }} 个冻结题集</span><span class="grow" /><NButton
          :loading="loading"
          @click="load"
          >刷新</NButton
        >
      </div>
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <p v-if="loading" role="status">正在加载…</p>
      <template v-else-if="!route.params.id"
        ><table v-if="suites.length" class="data-table">
          <thead>
            <tr>
              <th>题集</th>
              <th>题目数</th>
              <th>创建时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="suite in suites" :key="suite.id">
              <td>{{ suite.name }}</td>
              <td>{{ suite.case_count }}</td>
              <td>{{ new Date(suite.created_at).toLocaleString() }}</td>
              <td>
                <NButton text type="primary" @click="openRun(suite)">运行评测</NButton>
                <NButton text @click="openHistory(suite)">历史</NButton>
                <NButton text @click="exportSuite(suite)">导出</NButton>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else-if="!error" class="empty-state">
          尚未创建评测题集。新建题集并添加已确认计划后，才能运行评测。
        </p>
        <NPagination v-if="total > 20" v-model:page="page" :item-count="total" :page-size="20"
      /></template>
      <template v-else-if="result"
        ><p class="resource-title">{{ result.suite_name }}</p>
        <div class="metric-summary">
          <div v-for="(summary, configuration) in result.configurations" :key="configuration">
            <small
              >{{ String(configuration).startsWith('single') ? '单 Agent' : '双 Agent' }} · RAG
              {{ String(configuration).endsWith(':rag') ? '开' : '关' }} · 通过 / 全部</small
            >
            <strong>{{ summary.correct }} / {{ summary.total }}</strong>
            <p>已结束 {{ summary.finished }} 项</p>
          </div>
        </div>
        <section
          v-if="result.collaboration"
          class="collaboration-panel"
          aria-label="多智能体协作统计"
        >
          <h2>多智能体协作</h2>
          <dl class="collaboration-summary">
            <div>
              <dt>首轮复核拒绝</dt>
              <dd>{{ result.collaboration.dual_tasks_first_review_rejected }} 项任务</dd>
            </div>
            <div>
              <dt>验证角色报告问题</dt>
              <dd>{{ result.collaboration.all_execution_history.reported_issue_count }} 项</dd>
            </div>
            <div>
              <dt>修正后发布成功</dt>
              <dd>{{ result.collaboration.all_execution_history.repair_outcomes.published }} 组</dd>
            </div>
            <div>
              <dt>修正后失败 / 中断</dt>
              <dd>
                {{ result.collaboration.all_execution_history.repair_outcomes.failed }} /
                {{ result.collaboration.all_execution_history.repair_outcomes.interrupted }} 组
              </dd>
            </div>
          </dl>
          <p class="muted collaboration-note">
            问题数为验证角色报告，未经人工确认；修正结果按执行组统计，包含历史重试。
          </p>
          <section v-if="pairedQuality" class="paired-quality" aria-label="同题配对规则评分">
            <h3>同题配对规则评分</h3>
            <p v-if="pairedQuality.total_pairs" class="collaboration-note">
              可比评分覆盖：{{ qualityPairs }} /
              {{ pairedQuality.total_pairs }} 个预期配对组（已评分且排除取消和基础设施失败）。
            </p>
            <p v-else class="muted">尚无预期配对组</p>
            <dl v-if="qualityPairs" class="collaboration-summary">
              <div>
                <dt>双 Agent 胜（仅双通过）</dt>
                <dd>{{ pairedQuality.dual_only_passed }} 组</dd>
              </div>
              <div>
                <dt>单 Agent 胜（仅单通过）</dt>
                <dd>{{ pairedQuality.single_only_passed }} 组</dd>
              </div>
              <div>
                <dt>平：双方均通过</dt>
                <dd>{{ pairedQuality.both_passed }} 组</dd>
              </div>
              <div>
                <dt>平：双方均未通过</dt>
                <dd>{{ pairedQuality.both_failed }} 组</dd>
              </div>
            </dl>
            <p v-else class="muted">尚无可比评分样本</p>
            <p class="muted collaboration-note">
              待评分 {{ pairedQuality.pending_pairs }} 组 · 尚未配齐
              {{ pairedQuality.unpaired_cases }} 组 · 取消
              {{ pairedQuality.cancelled_pairs || 0 }} 组 · 基础设施失败
              {{ pairedQuality.infrastructure_pairs }} 组。按相同题目与 RAG
              配置配对，规则通过包含正确拒绝，不等于专家确认正确。
            </p>
            <p v-if="pairedQuality.total_pairs" class="muted collaboration-note">
              无重试耗时覆盖：{{ pairedQuality.successful_timing_pairs }} /
              {{ pairedQuality.total_pairs }} 个预期配对组<span
                v-if="pairedQuality.pair_coverage !== null"
                >（{{ (pairedQuality.pair_coverage * 100).toFixed(1) }}%）</span
              >；这是耗时样本覆盖，不是评分覆盖或收益。
            </p>
          </section>
          <p class="muted collaboration-note">仅描述现有配对样本，不用于证明速度或质量提升。</p>
          <h3>无重试成功配对</h3>
          <template v-if="result.collaboration.paired_without_retries.successful_pairs">
            <p>
              {{ result.collaboration.paired_without_retries.successful_pairs }} 对样本 ·
              {{ result.collaboration.paired_without_retries.timed_pairs }} 对有步骤耗时记录
            </p>
            <table class="data-table" aria-label="无重试配对耗时">
              <thead>
                <tr>
                  <th>平均步骤耗时</th>
                  <th>单 Agent</th>
                  <th>双 Agent</th>
                  <th>双 − 单</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th>已完成步骤耗时合计</th>
                  <td>
                    {{
                      measured(
                        result.collaboration.paired_without_retries.single_mean_seconds,
                        ' 秒',
                      )
                    }}
                  </td>
                  <td>
                    {{
                      measured(result.collaboration.paired_without_retries.dual_mean_seconds, ' 秒')
                    }}
                  </td>
                  <td>
                    {{
                      measured(
                        result.collaboration.paired_without_retries.mean_extra_seconds,
                        ' 秒',
                        true,
                      )
                    }}
                  </td>
                </tr>
              </tbody>
            </table>
            <p class="collaboration-note">
              平均调用差（双 − 单）：模型
              {{
                measured(
                  result.collaboration.paired_without_retries.mean_extra_model_calls,
                  ' 次',
                  true,
                )
              }}
              · 工具
              {{
                measured(
                  result.collaboration.paired_without_retries.mean_extra_tool_calls,
                  ' 次',
                  true,
                )
              }}
            </p>
          </template>
          <p v-else class="empty-state">尚无可比样本</p>
          <NCollapse
            ><NCollapseItem title="协作历史与统计口径" name="collaboration-history">
              <p class="muted">
                配对使用相同题目与 RAG
                配置，双方均成功且无重试或重复执行。步骤耗时不含排队和重试间隔；不代表专家质量提升。
              </p>
              <div class="collaboration-history-table">
                <table class="data-table" aria-label="协作执行历史汇总">
                  <thead>
                    <tr>
                      <th>范围</th>
                      <th>执行组 / 已复核</th>
                      <th>首轮拒绝 / 未知</th>
                      <th>报告问题</th>
                      <th>修正步骤 / 失败</th>
                      <th>复核步骤失败</th>
                      <th>基础设施失败步骤</th>
                      <th>修正进行中 / 已被后续替代</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="(groups, label) in {
                        初始执行: result.collaboration.initial_execution,
                        全部历史: result.collaboration.all_execution_history,
                      }"
                      :key="label"
                    >
                      <th>{{ label }}</th>
                      <td>{{ groups.execution_groups }} / {{ groups.reviewed_groups }}</td>
                      <td>
                        {{ groups.first_verification_rejected_groups }} /
                        {{ groups.first_verification_unknown_groups }}
                      </td>
                      <td>{{ groups.reported_issue_count }}</td>
                      <td>{{ groups.repair_step_attempts }} / {{ groups.repair_step_failures }}</td>
                      <td>{{ groups.verification_step_failures }}</td>
                      <td>{{ groups.infrastructure_failed_step_attempts }}</td>
                      <td>
                        {{ groups.repair_outcomes.in_progress }} /
                        {{ groups.repair_outcomes.superseded }}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <p class="collaboration-note">
                基础设施失败任务：单 Agent
                {{ result.collaboration.infrastructure_failures.single }} 项 · 双 Agent
                {{ result.collaboration.infrastructure_failures.dual }}
                项。原始步骤见下方任务的运行详情。
              </p>
            </NCollapseItem></NCollapse
          >
        </section>
        <NAlert v-if="result.scores.length < result.expected_jobs" type="warning"
          >任务创建尚未完整。<NButton :loading="busy" @click="resumeRun"
            >继续创建剩余任务</NButton
          ></NAlert
        >
        <table class="data-table">
          <thead>
            <tr>
              <th>题目</th>
              <th>配置</th>
              <th>状态</th>
              <th>规则评分</th>
              <th>模型 / 工具调用</th>
              <th>耗时</th>
              <th>费用</th>
              <th>运行</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="score in result.scores" :key="score.task_id">
              <td>{{ score.case_index + 1 }}</td>
              <td>
                {{ score.mode === 'single' ? '单 Agent' : '双 Agent' }} · RAG
                {{ score.rag ? '开' : '关' }}
              </td>
              <td>{{ statusLabel[score.status] }}</td>
              <td>
                {{ score.correct === null ? '待评分' : score.correct ? '通过' : '未通过' }}
                <NButton
                  v-if="score.correct !== null"
                  text
                  type="primary"
                  @click="scoreOpen = score"
                  >规则详情</NButton
                >
              </td>
              <td>{{ score.model_calls }} / {{ score.tool_calls }}</td>
              <td>{{ score.seconds === null ? '—' : score.seconds.toFixed(1) + ' 秒' }}</td>
              <td>
                {{ score.cost_cents == null ? '未知' : '¥' + (score.cost_cents / 100).toFixed(2) }}
              </td>
              <td>
                <RouterLink
                  :to="{
                    path: `/runs/${score.task_id}`,
                    query: { source: 'evaluation', sourceId: String(route.params.id) },
                  }"
                  >详情</RouterLink
                >
              </td>
            </tr>
          </tbody>
        </table></template
      >
      <AppModal v-model:show="showCreate" title="新建冻结题集" :width="680" :busy="busy"
        ><form class="form-stack" @submit.prevent="save">
          <NAlert v-if="error" type="error">{{ error }}</NAlert>
          <div class="suite-import">
            <span>导入已有题集（JSON）</span>
            <div>
              <NButton @click="suiteFileInput?.click()">选择 JSON 题集</NButton
              ><span v-if="draftCases.length" class="muted">当前 {{ draftCases.length }} 题</span>
            </div>
            <input
              ref="suiteFileInput"
              hidden
              type="file"
              accept=".json,application/json"
              aria-label="题集 JSON 文件"
              @change="importCases"
            />
          </div>
          <label>题集名称<NInput v-model:value="name" maxlength="120" /></label
          ><label
            >已有分析计划<NSelect
              v-model:value="taskId"
              filterable
              remote
              @search="findTasks"
              :options="availableTasks.map((item) => ({ label: item.question, value: item.id }))"
          /></label>
          <label v-if="selectedAnalytics"
            >通用分析标准结果（JSON）<NInput
              v-model:value="expectedResultText"
              type="textarea"
              :autosize="{ minRows: 3, maxRows: 7 }"
              :input-props="{ 'aria-label': '通用分析标准结果' }"
              placeholder='例如：{"sample_count":3,"/columns/金额/mean":"10.5"}'
          /></label>
          <p v-if="selectedAnalytics" class="muted">
            字段路径对应计算结果；含点的字段名可用 JSON Pointer，例如
            /columns/净额.CNY/mean。小数使用字符串，标准答案仅用于评分。
          </p>
          <div v-else-if="taskId" class="form-columns">
            <label>基期标准值<NInput v-model:value="baseline" placeholder="数字或不适用" /></label
            ><label
              >对比期标准值<NInput v-model:value="comparison" placeholder="数字或不适用"
            /></label>
          </div>
          <NCollapse
            ><NCollapseItem title="评分与对照设置" name="rules"
              ><label
                >预期拒绝代码（可选）<NInput
                  v-model:value="expectedErrorCode"
                  maxlength="64"
                  placeholder="用于验证明确的拒绝场景" /></label
              ><label v-if="expectedErrorCode.trim()"
                >预期拒绝信息（可选，精确匹配）<NInput
                  v-model:value="expectedErrorMessage"
                  maxlength="500"
              /></label>
              <NCheckbox v-model:checked="compareRag"
                >增加 RAG 开 / 关对照（需要已选知识版本）</NCheckbox
              >
              <div class="form-columns">
                <label>最低有效引用数<NInput v-model:value="minCitations" placeholder="0" /></label>
                <label
                  >禁止出现的结论<NInput
                    v-model:value="forbiddenClaims"
                    placeholder="逗号分隔，例如：营销导致"
                /></label>
              </div> </NCollapseItem
          ></NCollapse>
          <NAlert type="info"
            >保存后冻结题目、数据版本和计划。标准答案仅供评分，不发送给 Agent。</NAlert
          >
          <NButton
            :disabled="!manualReady || draftCases.length >= 60"
            :loading="busy"
            @click="addCase"
            >加入题集（{{ draftCases.length }} / 60）</NButton
          >
          <ol>
            <li v-for="(item, index) in draftCases" :key="index">
              {{ item.question }}
              <NButton size="tiny" @click="draftCases.splice(index, 1)">移除</NButton>
            </li>
          </ol>
        </form>
        <template #footer
          ><NButton :disabled="busy" @click="showCreate = false">取消</NButton
          ><NButton
            type="primary"
            :loading="busy"
            :disabled="!name?.trim() || (!draftCases.length && !manualReady)"
            @click="save"
            >保存题集</NButton
          ></template
        ></AppModal
      >
      <AppModal v-model:show="showRun" title="启动对照评测" :width="520" :busy="busy">
        <NAlert v-if="error" type="error">{{ error }}</NAlert>
        <p>{{ selected?.name }}</p>
        <p>
          将创建 {{ selected?.job_count || 0 }} 个分析任务，对照单/双
          Agent，使用相同数据、计划和调用上限。
        </p>
        <NAlert type="warning">运行会产生模型调用费用。</NAlert>
        <template #footer
          ><NButton :disabled="busy" @click="showRun = false">取消</NButton
          ><NButton type="primary" :loading="busy" @click="run">确认计划并启动</NButton></template
        >
      </AppModal>
      <NDrawer v-model:show="showHistory" width="min(600px, 100vw)"
        ><NDrawerContent title="历史运行" closable
          ><p>{{ selected?.name }}</p>
          <NAlert v-if="error" type="error">{{ error }}</NAlert>
          <p v-if="historyLoading" role="status" class="empty-state">正在加载历史…</p>
          <p v-else-if="!history.length && !error" class="empty-state">
            该题集尚未运行，启动评测后会在这里保留历史结果。
          </p>
          <div v-for="item in history" :key="item.id" class="history-run-row">
            <RouterLink :to="`/evaluations/${item.id}`" @click="showHistory = false">{{
              new Date(item.created_at).toLocaleString()
            }}</RouterLink>
          </div></NDrawerContent
        ></NDrawer
      >
      <AppModal :show="!!scoreOpen" title="规则评分" :width="520" @update:show="scoreOpen = null"
        ><dl v-if="scoreOpen" class="info-grid">
          <div>
            <dt>标准结果 / 预期拒绝</dt>
            <dd>{{ scoreOpen.checks.numeric_passed ? '通过' : '失败' }}</dd>
          </div>
          <div>
            <dt>引用</dt>
            <dd>{{ scoreOpen.checks.evidence_passed ? '通过' : '失败' }}</dd>
          </div>
          <div>
            <dt>结论规则</dt>
            <dd>{{ scoreOpen.checks.claim_rules_passed ? '通过' : '失败' }}</dd>
          </div>
        </dl></AppModal
      >
    </div></WorkspaceLayout
  >
</template>
<style scoped>
.suite-import {
  display: grid;
  gap: 8px;
  font-size: 13px;
}
.suite-import > div {
  display: flex;
  align-items: center;
  gap: 12px;
}
.score-differences {
  overflow-wrap: anywhere;
  color: var(--ink-3);
  font-size: 12px;
  line-height: 1.8;
}
.collaboration-panel {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: var(--panel-padding);
  background: var(--surface);
}
.collaboration-panel h2 {
  margin: 0 0 16px;
  font-size: 16px;
}
.collaboration-panel h3 {
  margin: 20px 0 10px;
  font-size: 14px;
}
.collaboration-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
  margin: 0;
}
.collaboration-summary dt {
  color: var(--muted);
  font-size: 12px;
}
.collaboration-summary dd {
  margin: 8px 0 0;
  font-weight: 600;
}
.collaboration-note {
  margin: 12px 0;
  font-size: 12px;
  line-height: 1.7;
}
.collaboration-history-table {
  overflow-x: auto;
}
.collaboration-history-table table {
  min-width: 900px;
  table-layout: fixed;
  width: 100%;
}
.collaboration-history-table th {
  white-space: normal;
}
</style>
