<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import AnalyticsResult from '@/modules/reports/AnalyticsResult.vue'
import TrendChart from '@/modules/reports/TrendChart.vue'
import type { AnalyticsCalculation, Report } from '@/modules/reports/api'

const props = defineProps<{ report: Report; kind: 'summary' | 'result' | 'trend' }>()
const content = computed(() => props.report.content)
const raw = computed(
  () =>
    content.value as unknown as
      | {
          analysis_kind?: string
          plan: { operation?: string }
          calculation: Record<string, unknown>
        }
      | undefined,
)
const analytics = computed(() =>
  raw.value?.analysis_kind === 'analytics'
    ? ({ ...raw.value.calculation, operation: raw.value.plan.operation } as AnalyticsCalculation)
    : null,
)
const trend = computed(() => {
  const rows = raw.value?.calculation.trend
  return Array.isArray(rows)
    ? rows
        .filter((item) => item && typeof item === 'object')
        .map((item) => ({
          period: `${item.start} · ${item.period === 'baseline' ? '基期' : '对比期'}`,
          value: item.value as string | number | null,
        }))
    : []
})
const unit = computed(() =>
  String(raw.value?.calculation.unit || raw.value?.calculation.currency || ''),
)
const sales = computed(() => {
  const value = raw.value?.calculation
  return value
    ? [
        ['基期值', value.baseline_total],
        ['对比期值', value.comparison_total],
        ['变化值', value.delta],
        ['单位', value.unit || value.currency],
      ]
    : []
})
</script>
<template>
  <div class="dashboard-widget-content">
    <template v-if="content">
      <ul v-if="kind === 'summary'" class="snapshot-claims">
        <li v-for="(claim, index) in content.analysis.claims.slice(0, 5)" :key="index">
          <span v-if="claim.kind !== 'observation'" class="claim-kind">{{
            claim.kind === 'hypothesis' ? '待验证假设' : '限制'
          }}</span>
          {{ claim.text }}
        </li>
      </ul>
      <AnalyticsResult v-else-if="analytics" :result="analytics" :mode="kind" />
      <template v-else-if="kind === 'trend'">
        <TrendChart v-if="trend.length" :observed="trend" title="报告中的实际趋势" :unit="unit" />
        <p v-else class="muted">该报告没有趋势结果。</p>
      </template>
      <dl v-else class="snapshot-statistics">
        <div v-for="(item, index) in sales" :key="index">
          <dt>{{ item[0] }}</dt>
          <dd>{{ item[1] ?? '不适用' }}</dd>
        </div>
      </dl>
    </template>
    <p v-else class="muted">报告结果暂不可用。</p>
    <RouterLink :to="`/reports/${report.id}`" class="snapshot-source">查看报告与证据</RouterLink>
  </div>
</template>
<style scoped>
.snapshot-claims {
  margin: 0;
  padding-left: 18px;
  color: var(--ink-2);
  line-height: 1.85;
}
.claim-kind {
  color: var(--ink-3);
  font-size: 11px;
  margin-right: 6px;
}
.snapshot-statistics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
  margin: 0;
}
.snapshot-statistics dt {
  color: var(--ink-3);
  font-size: 12px;
}
.snapshot-statistics dd {
  margin: 5px 0 0;
  font-size: 22px;
  font-variant-numeric: tabular-nums;
  color: var(--ink-1);
}
.snapshot-source {
  display: inline-flex;
  margin-top: 18px;
  font-size: 12px;
}
.dashboard-widget-content {
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
