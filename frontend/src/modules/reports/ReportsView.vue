<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import {
  NAlert,
  NButton,
  NDrawer,
  NDrawerContent,
  NDropdown,
  NPagination,
  NTabPane,
  NTabs,
  NTag,
} from 'naive-ui'
import SearchField from '@/shared/ui/SearchField.vue'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import { exportReport, getReport, listReports, type Report } from './api'
import { formatValue } from '@/modules/analysis/metrics'
import './reports.css'
import AnalyticsResult from './AnalyticsResult.vue'
import SourceQueryEvidence from './SourceQueryEvidence.vue'
import PlanSummary from '@/modules/analysis/PlanSummary.vue'
import type { AnalyticsCalculation } from './api'

const resultLabel: Record<string, string> = {
  baseline_total: '基期值',
  comparison_total: '对比期值',
  delta: '变化值',
  growth_rate: '变化率',
  baseline: '基期值',
  comparison: '对比期值',
  contribution: '变化贡献率',
}
const route = useRoute()
const reports = ref<Report[]>([])
const report = ref<Report | null>(null)
const page = ref(1)
const total = ref(0)
const query = ref('')
const search = ref('')
const error = ref('')
const loading = ref(false)
const exporting = ref(false)
const evidenceOpen = ref(false)
let controller: AbortController | undefined
const reportContent = computed(() => report.value?.content)
const content = computed(() =>
  reportContent.value?.analysis_kind === 'analytics' ? undefined : reportContent.value,
)
const analyticsContent = computed(() =>
  reportContent.value?.analysis_kind === 'analytics' ? reportContent.value : undefined,
)
const analyticsResult = computed(() =>
  analyticsContent.value
    ? ({
        ...analyticsContent.value.calculation,
        operation: analyticsContent.value.plan.operation,
      } as AnalyticsCalculation)
    : null,
)
function referenceLabel(reference: string) {
  const parts = reference.split('.')
  if (parts[0] === 'groups') {
    const group = content.value?.calculation.groups[Number(parts[1])]
    return `${group?.name || '分组'} · ${resultLabel[parts[2] || ''] || '计算结果'}`
  }
  return resultLabel[reference] || '计算依据'
}
const maxChange = computed(() =>
  Math.max(
    1,
    ...(content.value?.calculation.groups.map((item) => Math.abs(Number(item.delta))) || []),
  ),
)
const money = (value: string | null) => formatValue(value, content.value?.plan.metric_kind)
const unit = computed(() => content.value?.calculation.unit || content.value?.calculation.currency)
function submitSearch() {
  const changed = query.value !== search.value || page.value !== 1
  page.value = 1
  query.value = search.value
  if (!changed) void load()
}
async function load() {
  controller?.abort()
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = ''
  report.value = null
  try {
    if (route.params.id) {
      const result = await getReport(String(route.params.id), request.signal)
      if (!request.signal.aborted) report.value = result
    } else {
      const result = await listReports(page.value, query.value, request.signal)
      if (!request.signal.aborted) {
        reports.value = result.items
        total.value = result.total
      }
    }
  } catch (reason) {
    if (!request.signal.aborted)
      error.value = reason instanceof Error ? reason.message : '报告加载失败'
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}
async function download(format: 'html' | 'csv' | 'json') {
  if (!report.value) return
  exporting.value = true
  try {
    await exportReport(report.value.id, format)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '导出失败'
  } finally {
    exporting.value = false
  }
}
watch([() => route.params.id, page, query], load, { immediate: true })
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <WorkspaceLayout section="报告" section-icon="chart" section-path="/reports">
    <template v-if="!route.params.id" #search
      ><form @submit.prevent="submitSearch">
        <SearchField v-model="search" label="搜索报告" @search="submitSearch" /></form
    ></template>
    <div class="workspace-page">
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <div class="page-toolbar">
        <span v-if="!route.params.id" class="grow" />
        <template v-else
          ><RouterLink to="/reports">返回报告列表</RouterLink><span class="grow" />
          <NButton :disabled="!report" @click="evidenceOpen = true">口径与证据</NButton>
          <NDropdown
            trigger="click"
            :options="[
              { label: '报告网页（HTML）', key: 'html' },
              { label: '分组数据（CSV）', key: 'csv' },
              { label: '完整证据（JSON）', key: 'json' },
            ]"
            @select="(format) => download(format as 'html' | 'csv' | 'json')"
          >
            <NButton :disabled="!report || report.status !== 'published'" :loading="exporting"
              >导出报告</NButton
            >
          </NDropdown>
        </template>
        <NButton :loading="loading" @click="load">刷新</NButton>
      </div>
      <p v-if="loading" role="status">正在加载…</p>
      <template v-else-if="!route.params.id">
        <table v-if="reports.length" class="data-table">
          <thead>
            <tr>
              <th>报告</th>
              <th>计划版本</th>
              <th>发布时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in reports" :key="item.id">
              <td>
                {{ item.title }}
                <NTag v-if="item.status === 'invalidated'" size="small" type="warning"
                  >依据已失效</NTag
                >
              </td>
              <td>{{ item.plan_revision }}</td>
              <td>{{ new Date(item.created_at).toLocaleString() }}</td>
              <td><RouterLink :to="`/reports/${item.id}`">查看报告</RouterLink></td>
            </tr>
          </tbody>
        </table>
        <p v-else-if="!error" class="empty-state">
          {{
            query
              ? '没有匹配的报告，可清空搜索重试。'
              : '尚无已验证报告。分析完成并通过复核后，报告会显示在这里。'
          }}
        </p>
        <NPagination v-if="total > 20" v-model:page="page" :item-count="total" :page-size="20" />
      </template>
      <template v-else-if="report && analyticsContent && analyticsResult"
        ><section class="content-panel">
          <h2>{{ report.title }}</h2>
          <p class="muted">已发布报告 · 计划 v{{ report.plan_revision }}</p>
        </section>
        <section class="content-panel"><AnalyticsResult :result="analyticsResult" /></section>
        <section class="content-panel">
          <h3>分析结论</h3>
          <ul>
            <li v-for="(claim, index) in analyticsContent.analysis.claims" :key="index">
              <strong v-if="claim.kind !== 'observation'"
                >{{ claim.kind === 'hypothesis' ? '待验证假设' : '限制' }}：</strong
              >{{ claim.text }}
            </li>
          </ul>
        </section>
        <NDrawer v-model:show="evidenceOpen" width="min(720px, 100vw)"
          ><NDrawerContent title="计划、证据与检查" closable
            ><PlanSummary :plan="analyticsContent.plan" /><SourceQueryEvidence
              v-if="analyticsContent.source_query"
              :evidence="analyticsContent.source_query"
            />
            <h3>知识证据</h3>
            <section
              v-for="evidence in analyticsContent.evidence"
              :key="evidence.id"
              class="evidence-block"
            >
              <small>{{ evidence.id }}</small>
              <p class="evidence-text">{{ evidence.content }}</p>
            </section>
            <p v-if="!analyticsContent.evidence.length" class="muted">该报告没有知识片段引用。</p>
            <h3>程序检查</h3>
            <p>
              {{ analyticsContent.validation.coverage || '检查计算结果的不变量；不等于独立重算。' }}
            </p>
            <p v-for="(passed, name) in analyticsContent.validation.checks" :key="name">
              {{ name }}：{{ passed ? '通过' : '未通过' }}
            </p>
            <p v-for="limit in analyticsContent.validation.limitations" :key="limit" class="muted">
              {{ limit }}
            </p>
            <small
              >数据版本：{{ analyticsContent.dataset_version_id }} · SHA256：{{
                analyticsContent.source_sha256
              }}</small
            ></NDrawerContent
          ></NDrawer
        ></template
      >
      <template v-else-if="report && content">
        <NAlert v-if="report.status === 'invalidated'" type="warning"
          >报告引用的知识已撤回或失效，保留历史结果，暂不可导出。</NAlert
        >
        <div class="page-toolbar">
          <span class="resource-title">{{ report.title }}</span
          ><NTag :type="report.status === 'published' ? 'success' : 'warning'">{{
            report.status === 'published' ? '已验证' : '依据已失效'
          }}</NTag
          ><span class="grow" /><RouterLink
            :to="{
              path: `/runs/${report.task_id}`,
              query: { source: 'report', sourceId: report.id },
            }"
            >运行详情</RouterLink
          >
        </div>
        <div class="metric-summary">
          <div>
            <small>基期 · {{ unit }}</small
            ><strong>{{ money(content.calculation.baseline_total) }}</strong>
          </div>
          <div>
            <small>对比期 · {{ unit }}</small
            ><strong>{{ money(content.calculation.comparison_total) }}</strong>
          </div>
          <div>
            <small>变化额 · {{ unit }}</small
            ><strong>{{ money(content.calculation.delta) }}</strong>
          </div>
        </div>
        <section class="content-panel">
          <strong>结论与限制</strong>
          <ul>
            <li v-for="(claim, index) in content.analysis.claims" :key="index">
              <NTag v-if="claim.kind === 'hypothesis'" size="small" type="warning">待验证假设</NTag
              >{{ claim.text
              }}<small v-if="claim.result_refs.length"
                >（{{ claim.result_refs.map(referenceLabel).join('、') }}）</small
              >
            </li>
          </ul>
        </section>
        <section v-if="content.calculation.groups.length" class="content-panel">
          <NTabs type="line"
            ><NTabPane name="chart" tab="分组变化">
              <div class="page-toolbar">
                <span class="muted">单位：{{ unit }}</span>
              </div>
              <div class="report-bars">
                <div
                  v-for="group in content.calculation.groups"
                  :key="group.name"
                  class="report-bar-row"
                >
                  <span>{{ group.name }}</span>
                  <div class="report-bar-track" aria-hidden="true">
                    <div
                      class="report-bar-fill"
                      :class="{ negative: Number(group.delta) < 0 }"
                      :style="{ width: `${(Math.abs(Number(group.delta)) / maxChange) * 100}%` }"
                    />
                  </div>
                  <span>{{ money(group.delta) }}</span>
                </div>
              </div> </NTabPane
            ><NTabPane name="table" tab="明细数据"
              ><div class="table-scroll">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th>分组</th>
                      <th class="numeric">基期</th>
                      <th class="numeric">对比期</th>
                      <th class="numeric">变化</th>
                      <th class="numeric">对总变化贡献</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="group in content.calculation.groups" :key="group.name">
                      <td>{{ group.name }}</td>
                      <td class="numeric">{{ money(group.baseline) }}</td>
                      <td class="numeric">{{ money(group.comparison) }}</td>
                      <td class="numeric">{{ money(group.delta) }}</td>
                      <td class="numeric">
                        {{
                          group.contribution === null
                            ? '不适用'
                            : (Number(group.contribution) * 100).toFixed(2) + '%'
                        }}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div></NTabPane
            ></NTabs
          >
        </section>
        <section v-if="content.calculation.trend?.length" class="content-panel">
          <strong>时间趋势 · {{ unit }}</strong>
          <table class="data-table">
            <thead>
              <tr>
                <th>期间</th>
                <th>日期</th>
                <th class="numeric">{{ content.plan.metric }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="point in content.calculation.trend" :key="point.period + point.start">
                <td>{{ point.period === 'baseline' ? '基期' : '对比期' }}</td>
                <td>{{ point.start }}</td>
                <td class="numeric">{{ money(point.value) }}</td>
              </tr>
            </tbody>
          </table>
        </section>
        <NDrawer v-model:show="evidenceOpen" width="min(720px, 100vw)"
          ><NDrawerContent title="口径与证据" closable
            ><NTabs type="line" animated>
              <NTabPane name="plan" tab="分析口径"
                ><SourceQueryEvidence
                  v-if="content.source_query"
                  :evidence="content.source_query"
                />
                <section>
                  <p>{{ content.plan.definition }}</p>
                  <p>
                    基期：{{ content.plan.baseline.start }} 至
                    {{ content.plan.baseline.end }}；对比期：{{ content.plan.comparison.start }} 至
                    {{ content.plan.comparison.end }}
                  </p>
                  <p v-for="limit in content.plan.limitations" :key="limit">{{ limit }}</p>
                  <small>数据版本：{{ content.dataset_version_id }}</small>
                </section>
              </NTabPane>
              <NTabPane name="evidence" :tab="`知识证据（${content.evidence.length}）`">
                <section class="evidence-block" v-for="item in content.evidence" :key="item.id">
                  <strong>知识证据 · {{ item.id }}</strong>
                  <p class="evidence-text">{{ item.content }}</p>
                  <small>知识版本：{{ item.version_id }}</small>
                </section>
                <p v-if="!content.evidence.length" class="empty-state">
                  本报告未引用知识资料
                </p></NTabPane
              >
              <NTabPane name="checks" tab="数值校验">
                <section>
                  <p v-for="(passed, name) in content.validation.checks" :key="name">
                    {{ name }}：{{ passed ? '通过' : '未通过' }}
                  </p>
                </section>
              </NTabPane>
            </NTabs></NDrawerContent
          ></NDrawer
        >
      </template>
    </div>
  </WorkspaceLayout>
</template>
