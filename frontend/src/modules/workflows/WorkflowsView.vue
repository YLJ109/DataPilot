<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import {
  NAlert,
  NButton,
  NCheckbox,
  NDrawer,
  NDrawerContent,
  NDropdown,
  NInput,
  NInputNumber,
  NPagination,
  NSelect,
  NTag,
} from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import SearchField from '@/shared/ui/SearchField.vue'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import { versionPolicyLabel, dispatchError, runStatus, workflowStatus, getWorkflow } from './api'
import { useWorkflows } from './useWorkflows'
import type { Workflow } from './api'

const state = useWorkflows()
const route = useRoute()
let restoration = 0
watch(
  () => route.query.workflow,
  async (identifier) => {
    const current = ++restoration
    if (
      typeof identifier !== 'string' ||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(identifier)
    )
      return
    try {
      const workflow = await getWorkflow(identifier)
      if (current === restoration) state.openHistory(workflow)
    } catch (reason) {
      if (current === restoration)
        state.error.value = reason instanceof Error ? reason.message : '来源工作流加载失败'
    }
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  restoration++
})
const {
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
} = state
const customInterval = ref(false)
watch(editorOpen, (show) => {
  if (show) customInterval.value = ![60, 1440, 10080].includes(form.interval_minutes || 0)
})
const intervalPreset = computed({
  get: () => (customInterval.value ? 'custom' : String(form.interval_minutes)),
  set: (value: string) => {
    customInterval.value = value === 'custom'
    if (!customInterval.value) form.interval_minutes = Number(value)
  },
})
function intervalLabel(minutes: number) {
  return (
    ({ 60: '每小时', 1440: '每天', 10080: '每周' } as Record<number, string>)[minutes] ||
    `每 ${minutes} 分钟`
  )
}
function moreOptions(item: Workflow) {
  return [
    { label: '编辑设置', key: 'edit' },
    {
      label: item.status === 'active' ? '暂停自动运行' : '启用自动运行',
      key: item.status === 'active' ? 'pause' : 'resume',
      disabled: item.status !== 'active' && item.run_count >= item.max_runs,
    },
    { label: '归档', key: 'archive' },
  ]
}
function selectMore(key: string, item: Workflow) {
  if (key === 'edit') openEdit(item)
  else if (key === 'pause' || key === 'resume' || key === 'archive') openAction(key, item)
}
const reportOptions = computed(() => {
  const rows = new Map(reports.value.map((report) => [report.id, report]))
  if (selectedReport.value) rows.set(selectedReport.value.id, selectedReport.value)
  return [...rows.values()].map((report) => ({
    value: report.id,
    label: `${report.title}${report.status !== 'published' ? '（当前不可用）' : ''}`,
    disabled: report.status !== 'published',
  }))
})
const actionTitle = computed(
  () =>
    ({ pause: '暂停工作流', resume: '授权启用工作流', run: '立即运行一次', archive: '归档工作流' })[
      action.value?.kind || 'pause'
    ],
)
const formatTime = (value: string | null) => (value ? new Date(value).toLocaleString() : '—')
const periodUnit = (unit: 'day' | 'week' | 'month') =>
  ({ day: '日', week: '周', month: '月' })[unit]
function dateRange(plan: Record<string, unknown>, key: 'baseline' | 'comparison') {
  const value = plan[key]
  return value && typeof value === 'object' && 'start' in value && 'end' in value
    ? `${value.start} 至 ${value.end}`
    : ''
}
const budgetLabel = (cents: number) =>
  cents ? `¥${(cents / 100).toFixed(2)} / 次` : '按调用次数限制'
</script>

<template>
  <WorkspaceLayout section="分析工作流" section-icon="workflow" section-path="/workflows">
    <template #actions><NButton type="primary" @click="openCreate">新建工作流</NButton></template>
    <div class="workspace-page workflows-page">
      <div class="page-toolbar">
        <span class="muted">按确认口径与版本策略定期分析</span>
        <span class="grow" />
        <NButton :loading="loading" @click="load">刷新</NButton>
      </div>
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <p v-if="notice" class="notice success" role="status">{{ notice }}</p>
      <p v-if="loading" role="status">正在加载工作流…</p>
      <div v-else-if="items.length" class="workflow-table-wrap">
        <table class="data-table" aria-label="分析工作流">
          <thead>
            <tr>
              <th>工作流</th>
              <th>状态</th>
              <th>周期 / 次数</th>
              <th>单次预算</th>
              <th>下次计划</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td>
                <strong>{{ item.name }}</strong
                ><small
                  >{{ versionPolicyLabel(item.version_policy) }} · 模板修订
                  {{ item.revision }}</small
                ><small v-if="item.template.rolling_period"
                  >滚动比较：{{ item.template.rolling_period.count }} 个完整{{
                    periodUnit(item.template.rolling_period.unit)
                  }}
                  ·
                  {{
                    item.template.rolling_period.timezone === 'Asia/Shanghai' ? '北京时间' : 'UTC'
                  }}</small
                ><RouterLink :to="`/reports/${item.template.source_report_id}`"
                  >来源报告</RouterLink
                >
              </td>
              <td>
                <NTag
                  :bordered="false"
                  :type="
                    item.status === 'active'
                      ? 'success'
                      : item.status === 'exhausted'
                        ? 'warning'
                        : 'default'
                  "
                  >{{ workflowStatus[item.status] }}</NTag
                >
              </td>
              <td>
                {{ intervalLabel(item.interval_minutes)
                }}<small>已接受 {{ item.run_count }} / {{ item.max_runs }} 次</small>
              </td>
              <td>{{ budgetLabel(item.budget_cents) }}</td>
              <td>{{ formatTime(item.next_run_at) }}</td>
              <td>
                <div class="workflow-actions">
                  <NButton
                    size="small"
                    :disabled="item.run_count >= item.max_runs"
                    @click="openAction('run', item)"
                    >立即运行</NButton
                  >
                  <NButton size="small" quaternary @click="openHistory(item)">历史</NButton>
                  <NDropdown
                    trigger="click"
                    :options="moreOptions(item)"
                    @select="(key) => selectMore(key, item)"
                  >
                    <NButton size="small" quaternary :aria-label="`${item.name}的更多操作`"
                      >更多</NButton
                    >
                  </NDropdown>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <section v-else-if="!error" class="content-panel empty-state">
        <h2>还没有分析工作流</h2>
        <p>把已完成并通过复核的报告保存为定期分析任务。</p>
        <NButton @click="openCreate">从报告创建</NButton>
      </section>
    </div>

    <AppModal
      v-model:show="editorOpen"
      :title="editing ? '编辑工作流' : '从报告创建工作流'"
      :width="660"
      :busy="editorBusy"
    >
      <form class="form-stack" @submit.prevent="save">
        <NAlert v-if="editorError" type="error" role="alert">{{ editorError }}</NAlert>
        <template v-if="!editing">
          <div class="report-source-search">
            <SearchField
              v-model="reportSearch"
              label="搜索来源报告"
              placeholder="按报告标题搜索"
              @search="loadReports(1, true)"
            /><NButton :loading="reportsLoading" @click="loadReports(1, true)">查找</NButton>
          </div>
          <label
            >来源报告<NSelect
              :value="reportId"
              :options="reportOptions"
              :loading="reportsLoading || sourceLoading"
              clearable
              placeholder="选择已发布报告"
              @update:value="selectReport"
          /></label>
          <NPagination
            v-if="reportTotal > 20"
            :page="reportPage"
            :item-count="reportTotal"
            :page-size="20"
            @update:page="(page) => loadReports(page)"
          />
          <p v-if="!reportsLoading && !reports.length && !editorError" class="muted">
            没有符合搜索条件的报告。
          </p>
          <p v-if="sourceLoading" role="status">正在核验来源任务与确认计划…</p>
          <p v-else-if="sourceTaskId" class="muted">
            来源已核验。知识与关联表版本固定，主数据版本按所选策略处理。
          </p>
        </template>
        <label
          >工作流名称<NInput
            v-model:value="form.name"
            :maxlength="120"
            placeholder="例如：销售月报复核"
        /></label>
        <label
          >运行频率<NSelect
            v-model:value="intervalPreset"
            :options="[
              { label: '每小时', value: '60' },
              { label: '每天', value: '1440' },
              { label: '每周', value: '10080' },
              { label: '自定义间隔', value: 'custom' },
            ]"
        /></label>
        <label v-if="customInterval"
          >运行间隔（分钟）<NInputNumber
            v-model:value="form.interval_minutes"
            :min="15"
            :max="43200"
            :precision="0"
        /></label>
        <details class="workflow-advanced">
          <summary>
            运行限制与日期 · 最多 {{ form.max_runs }} 次 ·
            {{ budgetLabel(Math.round((form.budget_yuan || 0) * 100))
            }}{{ form.rolling_enabled ? ' · 已启用滚动期间' : '' }}
          </summary>
          <div class="form-stack">
            <label
              >最多运行次数<NInputNumber
                v-model:value="form.max_runs"
                :min="editing?.run_count || 1"
                :max="1000"
                :precision="0"
            /></label>
            <label
              >单次预算上限（元）<NInputNumber
                v-model:value="form.budget_yuan"
                :min="0"
                :max="1000"
                :precision="2"
            /></label>
            <p class="muted">预算为0时仍受调用次数限制，模型使用可能产生费用。</p>
            <NCheckbox v-model:checked="form.rolling_enabled" :disabled="!canRoll"
              >按完整期间滚动比较</NCheckbox
            >
            <p v-if="!canRoll" class="muted">滚动期间仅用于没有关联数据的销售对比计划。</p>
            <div v-if="form.rolling_enabled" class="form-columns">
              <label
                >期间单位<NSelect
                  v-model:value="form.rolling_unit"
                  :options="[
                    { label: '日', value: 'day' },
                    { label: '周', value: 'week' },
                    { label: '月', value: 'month' },
                  ]" /></label
              ><label
                >完整期间数量<NInputNumber
                  v-model:value="form.rolling_count"
                  :min="1"
                  :max="24"
                  :precision="0" /></label
              ><label
                >期间时区<NSelect
                  v-model:value="form.rolling_timezone"
                  :options="[
                    { label: '北京时间', value: 'Asia/Shanghai' },
                    { label: 'UTC', value: 'UTC' },
                  ]"
              /></label>
            </div>
            <p v-if="form.rolling_enabled" class="muted">
              最近 N 个完整单位与之前 N
              个完整单位比较，按所选时区计算，并在运行请求被接受时固定日期。不会改变原报告。
            </p>
          </div>
        </details>
        <label
          >数据更新方式<NSelect
            v-model:value="form.version_policy"
            :options="[
              { label: '沿用报告中的数据', value: 'pinned' },
              {
                label: '使用最新上传的数据',
                value: 'latest_ready',
                disabled: !canUseLatest,
              },
              { label: '每次刷新数据库', value: 'refresh_source', disabled: !canRequestRefresh },
            ]"
        /></label>
        <p v-if="!canUseLatest" class="muted">
          最新版本可用于没有关联数据的通用分析，或启用滚动期间的销售对比。
        </p>
        <NAlert type="info"
          >{{
            form.version_policy === 'refresh_source'
              ? '每次运行读取原报告已确认的数据库查询，并保存独立数据快照；重试沿用已保存快照。'
              : form.version_policy === 'latest_ready'
                ? '首次创建任务时选择同数据集最新已解析版本，并固定为本次数据快照；重试沿用该快照。字段不匹配时不会创建任务。'
                : '固定已确认版本，不自动读取新上传的数据。'
          }}错过多个周期只补一次；定期分析服务可用时按计划创建任务。</NAlert
        >
        <template v-if="form.version_policy === 'refresh_source'"
          ><NAlert v-if="!canRefresh" type="warning"
            >当前报告未提供可用的数据库查询来源。保存时将由服务端核验；没有已确认来源或连接已删除时无法保存。</NAlert
          >
          <p class="muted">
            刷新沿用已确认 SQL，不自动修改 WHERE
            日期；滚动期间只改变分析日期，查询必须覆盖需要的资料。
          </p>
          <details v-if="sourceRecipe">
            <summary>已确认的数据库查询（只读）</summary>
            <p class="muted">
              来源快照：{{ sourceRecipe.snapshot_id }} · 表：{{
                sourceRecipe.tables
                  .map((table) => `${table.schema_name}.${table.table_name}`)
                  .join('、')
              }}
            </p>
            <pre class="workflow-sql">{{ sourceRecipe.sql }}</pre>
          </details></template
        >
        <NAlert v-if="editing" type="warning"
          >保存修改会暂停工作流，修改后的配置需重新授权启用。已接受的运行保持原有模板，不会取消。</NAlert
        >
        <p v-else class="muted">
          保存后默认暂停；勾选下方授权才会自动运行并可能产生模型费用。手动与自动运行共用次数上限。
        </p>
        <NCheckbox v-if="!editing" v-model:checked="form.execution_authorized"
          >我同意按以上版本策略、周期、次数与单次预算自动创建分析任务，接受可能产生的模型费用。</NCheckbox
        >
      </form>
      <template #footer
        ><NButton :disabled="editorBusy" @click="editorOpen = false">取消</NButton
        ><NButton
          type="primary"
          :loading="editorBusy"
          :disabled="!editing && (!sourceTaskId || sourceLoading)"
          @click="save"
          >{{
            editing ? '保存并暂停' : form.execution_authorized ? '保存并授权' : '保存为暂停'
          }}</NButton
        ></template
      >
    </AppModal>

    <AppModal
      :show="Boolean(action)"
      :title="actionTitle"
      :busy="actionBusy"
      @update:show="(show) => !show && (action = null)"
    >
      <div v-if="action" class="form-stack">
        <NAlert v-if="actionError" type="error" role="alert">{{ actionError }}</NAlert>
        <p>
          <strong>{{ action.workflow.name }}</strong> ·
          {{ versionPolicyLabel(action.workflow.version_policy) }}
        </p>
        <p v-if="action.kind === 'run'">
          本次请求被接受后将消耗 1 次额度，随后等待创建任务与执行分析。重试同一次请求不会重复计次。
        </p>
        <p v-if="action.kind === 'resume'">
          按{{ intervalLabel(action.workflow.interval_minutes) }}的频率创建分析任务，最多共
          {{ action.workflow.max_runs }} 次；已接受 {{ action.workflow.run_count }} 次。
        </p>
        <p v-if="action.kind === 'run' || action.kind === 'resume'">
          单次{{ budgetLabel(action.workflow.budget_cents) }}，可能产生模型费用。{{
            action.workflow.version_policy === 'refresh_source'
              ? '本次运行将读取已确认数据库查询并保存快照；SQL日期不自动改写。'
              : action.workflow.version_policy === 'latest_ready'
                ? '本次首次创建任务时选择最新已解析版本并固定，重试不会更换版本。'
                : '固定数据与口径不随新版本自动变化。'
          }}
        </p>
        <p
          v-if="
            action.workflow.template.rolling_period &&
            (action.kind === 'run' || action.kind === 'resume')
          "
        >
          期间规则：最近 {{ action.workflow.template.rolling_period.count }} 个完整{{
            periodUnit(action.workflow.template.rolling_period.unit)
          }}与之前相同长度比较；按{{
            action.workflow.template.rolling_period.timezone === 'Asia/Shanghai'
              ? '北京时间'
              : 'UTC'
          }}在接受运行时固定日期。
        </p>
        <NAlert v-if="action.kind === 'pause' || action.kind === 'archive'" type="warning"
          >停止后续定期分析；已接受的运行（包括等待创建任务的运行）不会取消。归档后仍保留历史与关联任务。</NAlert
        >
        <NCheckbox v-else v-model:checked="actionAuthorized"
          >我明确同意{{
            action.kind === 'run' ? '本次' : '按计划'
          }}执行及可能产生的费用。</NCheckbox
        >
      </div>
      <template #footer
        ><NButton :disabled="actionBusy" @click="action = null">取消</NButton
        ><NButton
          type="primary"
          :loading="actionBusy"
          :disabled="(action?.kind === 'run' || action?.kind === 'resume') && !actionAuthorized"
          @click="confirmAction"
          >确认</NButton
        ></template
      >
    </AppModal>

    <NDrawer v-model:show="historyOpen" :width="760"
      ><NDrawerContent :title="`${historyWorkflow?.name || ''} · 运行历史`" closable>
        <div class="workspace-page">
          <div class="page-toolbar">
            <span class="muted">任务已创建不代表分析已完成，最终结果请查看关联任务。</span
            ><span class="grow" /><NButton :loading="historyLoading" @click="loadHistory()"
              >刷新</NButton
            >
          </div>
          <NAlert v-if="historyError" type="error" role="alert">{{ historyError }}</NAlert>
          <p v-if="historyLoading" role="status">正在加载运行历史…</p>
          <table v-else-if="history.length" class="data-table" aria-label="工作流运行历史">
            <thead>
              <tr>
                <th>计划时间</th>
                <th>模板</th>
                <th>任务创建状态</th>
                <th>结果</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="run in history" :key="run.id">
                <td>{{ formatTime(run.due_at) }}</td>
                <td>
                  修订 {{ run.workflow_revision
                  }}<small>{{ versionPolicyLabel(run.template.version_policy || 'pinned') }}</small
                  ><small
                    v-if="
                      (run.template.version_policy === 'latest_ready' ||
                        run.template.version_policy === 'refresh_source') &&
                      !run.template.resolved_version_id
                    "
                    >数据版本尚未固定</small
                  ><small v-else class="run-version"
                    >实际版本：{{ run.template.dataset_version_id }}</small
                  >
                  <details class="workflow-run-detail">
                    <summary>数据与期间</summary>
                    <p v-if="run.template.period_anchor">
                      期间确定时间：{{ formatTime(run.template.period_anchor) }}
                    </p>
                    <p v-if="dateRange(run.template.plan, 'baseline')">
                      基期：{{ dateRange(run.template.plan, 'baseline') }}
                    </p>
                    <p v-if="dateRange(run.template.plan, 'comparison')">
                      对比期：{{ dateRange(run.template.plan, 'comparison') }}
                    </p>
                    <p v-if="run.template.source_refresh">
                      数据库来源：{{ run.template.source_refresh.source_id }}<br />原查询快照：{{
                        run.template.source_refresh.snapshot_id
                      }}
                    </p>
                    <p v-if="run.template.source_refresh">
                      查询表：{{
                        run.template.source_refresh.tables
                          .map((table) => `${table.schema_name}.${table.table_name}`)
                          .join('、')
                      }}
                    </p>
                    <p v-if="run.template.resolved_version_id">
                      实际版本：{{ run.template.resolved_version_id }}
                    </p>
                  </details>
                </td>
                <td>
                  {{ runStatus[run.status]
                  }}<small v-if="run.error_code">{{ dispatchError(run.error_code) }}</small>
                </td>
                <td>
                  <RouterLink
                    v-if="run.task_id"
                    :to="{
                      path: `/runs/${run.task_id}`,
                      query: { source: 'workflow', sourceId: historyWorkflow?.id },
                    }"
                    >查看分析进度</RouterLink
                  ><span v-else>尚无任务</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-else-if="!historyError" class="empty-state">
            {{ historyPage === 1 ? '尚无已接受运行。' : '本页没有更多运行记录。' }}
          </p>
          <div class="history-pages">
            <NButton
              :disabled="historyLoading || historyPage <= 1"
              @click="loadHistory(historyPage - 1)"
              >上一页</NButton
            ><span>第 {{ historyPage }} 页</span
            ><NButton
              :disabled="historyLoading || history.length < 20"
              @click="loadHistory(historyPage + 1)"
              >下一页</NButton
            >
          </div>
        </div>
      </NDrawerContent></NDrawer
    >
  </WorkspaceLayout>
</template>

<style scoped>
.workflow-advanced {
  border: 1px solid var(--line-soft);
  border-radius: 8px;
  padding: 12px;
}
.workflow-advanced summary {
  cursor: pointer;
  color: var(--ink-3);
}
.workflow-advanced[open] summary {
  margin-bottom: 16px;
}
.workflow-sql {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 200px;
  overflow: auto;
  background: var(--canvas);
  padding: 12px;
  border-radius: var(--radius-md);
  font-size: 12px;
  line-height: 1.8;
}
.workflow-run-detail {
  margin-top: 8px;
  max-width: 300px;
  font-size: 12px;
  line-height: 1.8;
}
.workflow-run-detail p {
  white-space: normal;
  overflow-wrap: anywhere;
  margin: 6px 0;
}
.workflow-run-detail summary {
  cursor: pointer;
  color: var(--primary);
}
.workflow-table-wrap {
  min-width: 0;
  overflow: auto;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background: var(--surface);
}
.workflow-table-wrap table {
  min-width: 940px;
}
.workflows-page small,
.data-table small {
  display: block;
  margin-top: 5px;
  color: var(--ink-3);
  font-size: 12px;
  font-weight: 400;
}
.workflow-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
  max-width: 310px;
}
.report-source-search,
.history-pages {
  display: flex;
  align-items: center;
  gap: 8px;
}
.history-pages {
  justify-content: flex-end;
}
.muted {
  color: var(--ink-3);
  font-size: 13px;
  line-height: 1.7;
}
.empty-state h2 {
  margin: 0 0 8px;
  font-size: 16px;
  color: var(--ink);
}
</style>
