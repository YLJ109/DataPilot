<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { NAlert, NButton, NInput, NPagination, NSelect } from 'naive-ui'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import AppModal from '@/shared/ui/AppModal.vue'
import SearchField from '@/shared/ui/SearchField.vue'
import DashboardWidget from './DashboardWidget.vue'
import { useDashboards } from './useDashboards'

const {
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
} = useDashboards()
const kinds = [
  { label: '结论摘要', value: 'summary' },
  { label: '统计结果', value: 'result' },
  { label: '趋势图', value: 'trend' },
]
const spans = [
  { label: '半宽', value: 1 },
  { label: '整行', value: 2 },
]
const unavailableText = (reason?: string | null) =>
  ({
    workflow_no_success: '此工作流尚无成功报告。',
    report_unavailable: '最新成功报告已不可用，当前不展示历史结果。',
    dashboard_trend_unavailable: '最新报告没有可展示的趋势结果。',
    workflow_unavailable: '关联工作流不可用。',
  })[reason || ''] || '来源报告已不可用，请编辑看板移除或替换该组件。'
const dateText = (value: string) => new Date(value).toLocaleString('zh-CN', { hour12: false })
</script>

<template>
  <WorkspaceLayout section="业务看板" section-icon="dashboard" section-path="/dashboards">
    <template v-if="!selectedId" #search>
      <form @submit.prevent="submitSearch">
        <SearchField v-model="search" label="搜索看板" :maxlength="120" @search="submitSearch" />
      </form>
    </template>
    <div class="workspace-page dashboard-page">
      <div class="page-toolbar">
        <RouterLink v-if="selectedId" to="/dashboards">返回看板列表</RouterLink>
        <span class="grow" />
        <NButton :loading="loading" @click="load">刷新</NButton>
        <NButton v-if="detail" @click="openEditor(detail)">编辑看板</NButton>
        <NButton v-if="detail" type="error" secondary @click="removeTarget = detail">删除</NButton>
        <NButton v-if="!selectedId" type="primary" @click="openEditor()">新建看板</NButton>
      </div>
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <div v-if="loading" class="empty-state" role="status">正在读取看板…</div>
      <template v-else-if="!error && detail">
        <section class="dashboard-heading">
          <div>
            <h1>{{ detail.name }}</h1>
            <p>
              报告组件 · 布局版本 {{ detail.revision }} · 更新于
              {{ dateText(detail.updated_at) }}
            </p>
          </div>
        </section>
        <div v-if="!detail.resolved_widgets.length" class="content-panel empty-state">
          尚未添加报告组件，编辑看板以选择已发布报告。
        </div>
        <div v-else class="dashboard-grid">
          <section
            v-for="widget in detail.resolved_widgets"
            :key="widget.id"
            class="content-panel dashboard-card"
            :class="{ 'full-width': widget.span === 2 }"
          >
            <header>
              <h2>{{ widget.title || widget.report?.title || '报告组件' }}</h2>
              <span class="muted">{{
                kinds.find((item) => item.value === widget.kind)?.label
              }}</span>
            </header>
            <p class="muted">
              {{
                widget.report_policy === 'workflow_latest'
                  ? `跟随工作流：${widget.workflow_name || '工作流不可用'}`
                  : '固定报告'
              }}<template v-if="widget.report">
                · 报告生成于 {{ dateText(widget.report.created_at) }}</template
              >
            </p>
            <p
              v-if="
                widget.report_policy === 'workflow_latest' &&
                widget.status === 'ready' &&
                [
                  'failed',
                  'cancelled',
                  'pending',
                  'running',
                  'awaiting_approval',
                  'queued',
                  'dispatching',
                  'dispatched',
                ].includes(widget.latest_run_status || '')
              "
              class="muted"
            >
              最近运行尚未产生可用报告，当前显示上次成功报告。
            </p>
            <details v-if="widget.report_policy === 'workflow_latest'" class="muted">
              <summary>历史来源</summary>
              <RouterLink :to="`/reports/${widget.report_id}`">最初选择的报告</RouterLink>
              <p v-if="widget.workflow_run_id">
                运行记录：{{ widget.workflow_run_id }} · 配置版本 {{ widget.workflow_revision }}
              </p>
              <RouterLink v-if="widget.workflow_id" to="/workflows">查看工作流历史</RouterLink>
              <p v-if="widget.resolved_report_id && !widget.report">
                实际报告标识：{{ widget.resolved_report_id }}
              </p>
            </details>
            <DashboardWidget
              v-if="widget.status === 'ready' && widget.report"
              :report="widget.report"
              :kind="widget.kind"
            />
            <p v-else class="widget-unavailable" role="status">
              {{ unavailableText(widget.reason) }}
            </p>
          </section>
        </div>
      </template>
      <template v-else-if="!error && !selectedId">
        <table v-if="items.length" class="data-table" aria-label="看板列表">
          <thead>
            <tr>
              <th>看板名称</th>
              <th>组件数量</th>
              <th>更新时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td>
                <RouterLink :to="`/dashboards/${item.id}`">{{ item.name }}</RouterLink>
              </td>
              <td>{{ item.widgets.length }}</td>
              <td>{{ dateText(item.updated_at) }}</td>
              <td>
                <NButton text @click="openEditor(item)">编辑</NButton
                ><NButton text type="error" @click="removeTarget = item">删除</NButton>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-else class="content-panel empty-state">
          {{ search.trim() ? '没有匹配的看板。' : '尚无看板，创建后可将已发布报告组合展示。' }}
        </div>
        <div v-if="total > 20" class="pagination-row">
          <NPagination
            v-model:page="page"
            :page-count="Math.ceil(total / 20)"
            :disabled="loading"
          />
        </div>
      </template>
    </div>

    <AppModal
      v-model:show="editorOpen"
      :title="editing ? '编辑看板' : '新建看板'"
      :busy="busy"
      :width="900"
    >
      <form id="dashboard-editor" class="form-stack" @submit.prevent="save">
        <NAlert v-if="editorError" :type="conflict ? 'warning' : 'error'" role="alert">
          {{ editorError }}
          <NButton v-if="conflict" class="conflict-action" size="small" @click="rebaseRevision"
            >读取最新版本号，保留当前编辑</NButton
          >
        </NAlert>
        <NAlert v-if="revisionNotice" type="warning">{{ revisionNotice }}</NAlert>
        <label
          >看板名称<NInput
            v-model:value="draft.name"
            :maxlength="120"
            :input-props="{ 'aria-label': '看板名称' }"
            placeholder="例如：经营分析报告集"
            :disabled="busy"
        /></label>
        <div class="editor-section-heading">
          <span
            >报告组件 <span class="muted">{{ draft.widgets.length }}/12</span></span
          ><NButton size="small" :disabled="busy || draft.widgets.length >= 12" @click="addWidget"
            >添加组件</NButton
          >
        </div>
        <NAlert v-if="reportsError" type="error" role="alert"
          >{{ reportsError }}<NButton size="small" @click="loadReports()">重试</NButton></NAlert
        >
        <NAlert v-if="workflowsError" type="error" role="alert"
          >{{ workflowsError }}<NButton size="small" @click="loadWorkflows">重试</NButton></NAlert
        >
        <p class="muted">
          固定报告不会改变；跟随工作流时仅显示已成功并通过验证的报告。刷新看板不会运行分析。
        </p>
        <p v-if="!draft.widgets.length" class="muted">可先保存空看板，再逐步添加报告组件。</p>
        <fieldset
          v-for="(widget, index) in draft.widgets"
          :key="widget.id"
          class="widget-editor"
          :disabled="busy"
        >
          <legend>组件 {{ index + 1 }}</legend>
          <div class="widget-fields">
            <label
              >来源报告<NSelect
                :value="widget.report_id"
                @update:value="(value) => changeReport(index, value)"
                :disabled="busy"
                :aria-label="`组件${index + 1}引用报告`"
                filterable
                remote
                :loading="reportsLoading"
                :options="reportOptions"
                placeholder="搜索并选择已发布报告"
                @search="(value) => loadReports(true, value)"
            /></label>
            <label
              >报告更新方式<NSelect
                :disabled="busy"
                :value="widget.report_policy || 'pinned'"
                :options="[
                  { label: '固定报告', value: 'pinned' },
                  { label: '跟随工作流最新成功报告', value: 'workflow_latest' },
                ]"
                @update:value="(value) => changePolicy(index, value)"
            /></label>
            <label v-if="widget.report_policy === 'workflow_latest'"
              >关联工作流<NSelect
                :disabled="busy"
                v-model:value="widget.workflow_id"
                :options="workflowOptions(widget.report_id)"
                :loading="workflowsLoading"
                placeholder="选择由此报告创建的工作流"
            /></label>
            <label
              >组件类型<NSelect
                v-model:value="widget.kind"
                :disabled="busy"
                :options="kinds"
                :aria-label="`组件${index + 1}类型`"
            /></label>
          </div>
          <details class="widget-display-settings">
            <summary>显示设置 · {{ widget.span === 2 ? '整行' : '半行' }}宽度</summary>
            <div class="widget-fields">
              <label
                >显示标题<NInput
                  v-model:value="widget.title"
                  :disabled="busy"
                  :maxlength="120"
                  :input-props="{ 'aria-label': `组件${index + 1}标题` }"
                  placeholder="留空使用报告标题"
              /></label>
              <label
                >组件宽度<NSelect
                  v-model:value="widget.span"
                  :disabled="busy"
                  :options="spans"
                  :aria-label="`组件${index + 1}宽度`"
              /></label>
            </div>
            <div class="widget-actions">
              <NButton
                size="small"
                :disabled="index === 0 || busy"
                :aria-label="`上移组件${index + 1}`"
                @click="moveWidget(index, -1)"
                >上移</NButton
              ><NButton
                size="small"
                :disabled="index === draft.widgets.length - 1 || busy"
                :aria-label="`下移组件${index + 1}`"
                @click="moveWidget(index, 1)"
                >下移</NButton
              >
            </div>
          </details>
          <div class="widget-actions">
            <NButton
              size="small"
              type="error"
              :disabled="busy"
              :aria-label="`移除组件${index + 1}`"
              @click="draft.widgets.splice(index, 1)"
              >移除</NButton
            >
          </div>
        </fieldset>
        <div v-if="reportTotal > 20" class="report-pagination">
          <span class="muted">报告选项</span
          ><NPagination
            v-model:page="reportPage"
            :page-count="Math.ceil(reportTotal / 20)"
            :disabled="reportsLoading"
            @update:page="() => loadReports()"
          />
        </div>
      </form>
      <template #footer
        ><NButton :disabled="busy" @click="editorOpen = false">取消</NButton
        ><NButton type="primary" :loading="busy" :disabled="!validDraft || conflict" @click="save"
          >保存看板</NButton
        ></template
      >
    </AppModal>

    <AppModal
      :show="!!removeTarget"
      title="删除看板"
      :busy="busy"
      @update:show="(show) => !show && (removeTarget = null)"
    >
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <p>确认删除「{{ removeTarget?.name }}」？引用的报告仍会保留。</p>
      <template #footer
        ><NButton :disabled="busy" @click="removeTarget = null">取消</NButton
        ><NButton type="error" :loading="busy" @click="remove">删除看板</NButton></template
      >
    </AppModal>
  </WorkspaceLayout>
</template>

<style scoped>
.widget-display-settings {
  border-top: 1px solid var(--line-soft);
  padding-top: 12px;
}
.widget-display-settings summary {
  cursor: pointer;
  color: var(--ink-3);
}
.widget-display-settings[open] summary {
  margin-bottom: 12px;
}
.dashboard-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 0 8px;
}
.dashboard-heading h1 {
  font-size: 21px;
  font-weight: 600;
  margin: 0 0 7px;
  color: var(--ink-1);
}
.dashboard-heading p {
  font-size: 12px;
  color: var(--ink-3);
  margin: 0;
}
.dashboard-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--section-gap);
  align-items: start;
}
.full-width {
  grid-column: 1/-1;
}
.dashboard-card {
  box-shadow: 0 4px 20px rgb(58 88 144 / 3%);
}
.dashboard-card header {
  display: flex;
  gap: 12px;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 18px;
}
.dashboard-card h2 {
  font-size: 15px;
  font-weight: 600;
  margin: 0;
  overflow-wrap: anywhere;
}
.dashboard-card header > .muted {
  font-size: 11px;
  flex-shrink: 0;
}
.widget-unavailable {
  padding: 20px 0;
  color: var(--ink-3);
  font-size: 13px;
}
.editor-section-heading,
.widget-actions,
.report-pagination {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
}
.widget-editor {
  min-width: 0;
  margin: 0;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--subtle);
}
.widget-editor legend {
  font-size: 12px;
  color: var(--ink-3);
  padding: 0 6px;
}
.widget-fields {
  display: grid;
  grid-template-columns: 2fr 2fr 1fr 1fr;
  gap: 12px;
}
.widget-fields label {
  min-width: 0;
}
.widget-actions {
  margin-top: 14px;
}
.snapshot-note {
  margin: 0;
  color: var(--ink-3);
  font-size: 12px;
}
.conflict-action {
  margin-top: 8px;
  display: flex;
  width: max-content;
}
.pagination-row {
  display: flex;
  justify-content: flex-end;
}
</style>
