<script setup lang="ts">
import { computed } from 'vue'
type Point = { period: string; value: string | number | null }
const props = withDefaults(
  defineProps<{ observed: Point[]; forecast?: Point[]; title?: string; unit?: string }>(),
  { forecast: () => [], title: '实际趋势', unit: '' },
)
const points = computed(() => [...props.observed, ...props.forecast])
const finite = computed(() =>
  points.value.map((p) => (p.value === null ? NaN : Number(p.value))).filter(Number.isFinite),
)
const minimum = computed(() => Math.min(...finite.value))
const maximum = computed(() => Math.max(...finite.value))
const y = (n: number) => 150 - ((n - minimum.value) / (maximum.value - minimum.value || 1)) * 125
const x = (i: number) => 35 + (i / Math.max(1, points.value.length - 1)) * 590
function segments(rows: Point[], offset: number) {
  let path = ''
  let connected = false
  for (let i = 0; i < rows.length; i++) {
    const raw = rows[i]?.value
    const n = raw === null ? NaN : Number(raw)
    if (!Number.isFinite(n)) {
      connected = false
      continue
    }
    path += `${connected ? 'L' : 'M'}${x(offset + i)},${y(n)} `
    connected = true
  }
  return path
}
const actualPath = computed(() => segments(props.observed, 0))
const forecastPath = computed(() =>
  props.forecast.length
    ? segments(
        [...props.observed.slice(-1), ...props.forecast],
        Math.max(0, props.observed.length - 1),
      )
    : '',
)
</script>
<template>
  <figure class="trend-chart">
    <figcaption>
      {{ title }} <span v-if="unit">· {{ unit }}</span>
    </figcaption>
    <svg
      v-if="finite.length"
      viewBox="0 0 650 190"
      role="img"
      :aria-label="`${title}，实际值${observed.length}期，预测值${forecast.length}期`"
    >
      <line x1="35" y1="150" x2="625" y2="150" stroke="var(--line)" />
      <text x="2" y="22">
        {{ maximum.toLocaleString(undefined, { maximumFractionDigits: 2 }) }}
      </text>
      <text x="2" y="165">
        {{ minimum.toLocaleString(undefined, { maximumFractionDigits: 2 }) }}
      </text>
      <path :d="actualPath" fill="none" stroke="#3569ed" stroke-width="2.5" />
      <path
        v-if="forecastPath"
        :d="forecastPath"
        fill="none"
        stroke="#8c61d2"
        stroke-width="2.5"
        stroke-dasharray="6 4"
      />
      <text x="35" y="185">{{ points[0]?.period }}</text>
      <text x="625" y="185" text-anchor="end">{{ points.at(-1)?.period }}</text>
    </svg>
    <p v-else class="muted">没有可绘制的有限数值。</p>
    <p class="legend">
      蓝色实线：实际值 <span v-if="forecast.length">· 紫色虚线：预测值（无置信区间）</span>
    </p>
  </figure>
</template>
<style scoped>
.trend-chart {
  margin: 0;
  min-width: 0;
}
.trend-chart figcaption {
  font-weight: 600;
  margin-bottom: 12px;
}
.trend-chart svg {
  width: 100%;
  max-height: 280px;
  overflow: visible;
}
.trend-chart text,
.legend {
  font-size: 11px;
  fill: var(--ink-3);
  color: var(--ink-3);
}
.legend {
  margin: 8px 0;
}
</style>
