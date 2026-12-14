<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton, NInput, NSelect } from 'naive-ui'
import type { SalesPlan as Plan } from './api'
import { metricOptions } from './metrics'
const props = defineProps<{
  plan: Plan
  columns: string[]
  relatedColumns?: Record<string, string[]>
  busy: boolean
  readonly?: boolean
}>()
const emit = defineEmits<{ save: [plan: Plan]; dirty: [value: boolean] }>()
const copy = (plan: Plan): Plan => JSON.parse(JSON.stringify(plan)) as Plan
function draftOf(plan: Plan) {
  const value = copy(plan)
  value.metric_kind ||= 'net_sales'
  value.dimension_columns ||= value.dimension_column ? [value.dimension_column] : []
  value.trend ||= 'none'
  value.joins ||= []
  value.subtract_columns ||= []
  return value
}
const draft = ref(draftOf(props.plan))
const filters = ref(
  Object.entries(props.plan.filters).map(([column, values]) => ({
    column,
    values: values.join('，'),
  })),
)
function payload(): Plan {
  return {
    ...copy(draft.value),
    dimension_column: draft.value.dimension_columns?.[0] || null,
    filters: Object.fromEntries(
      filters.value
        .filter((item) => item.column && item.values.trim())
        .map((item) => [
          item.column,
          item.values
            .split(/[,，]/)
            .map((value) => value.trim())
            .filter(Boolean),
        ]),
    ),
  }
}
watch(
  () => props.plan,
  (value, previous) => {
    if (JSON.stringify(value) === JSON.stringify(previous)) return
    draft.value = draftOf(value)
    filters.value = Object.entries(value.filters).map(([column, values]) => ({
      column,
      values: values.join('，'),
    }))
  },
)
watch(
  [draft, filters, () => props.plan],
  () => {
    const normalized = {
      ...draftOf(props.plan),
      dimension_column: draftOf(props.plan).dimension_columns?.[0] || null,
    }
    emit('dirty', JSON.stringify(payload()) !== JSON.stringify(normalized))
  },
  { deep: true, immediate: true },
)
const allColumns = computed(() => [
  ...props.columns,
  ...(draft.value.joins || []).flatMap((join) => {
    const columns =
      join.kind === 'refund'
        ? join.amount_column
          ? [join.amount_column]
          : []
        : props.relatedColumns?.[join.version_id] || []
    return columns.map((column) => `${join.alias}.${column}`)
  }),
])
const options = computed(() => allColumns.value.map((value) => ({ label: value, value })))
const relatedOptions = computed(() =>
  Object.keys(props.relatedColumns || {}).map((value, index) => ({
    label: `关联表 ${index + 1} · ${value.slice(0, 8)}（${(props.relatedColumns?.[value] || []).slice(0, 3).join('、')}）`,
    value,
  })),
)
const disabled = computed(() => props.busy || props.readonly)
const filterError = computed(
  () =>
    filters.value.some((item) => !item.column || !item.values.trim()) ||
    new Set(filters.value.map((item) => item.column)).size !== filters.value.length,
)
function changeJoinVersion(index: number, value: string) {
  const join = draft.value.joins?.[index]
  if (join) {
    join.version_id = value
    join.right_key = ''
    join.amount_column = null
  }
}
function availableBefore(index: number) {
  const result = [...props.columns]
  for (const join of (draft.value.joins || []).slice(0, index)) {
    const fields =
      join.kind === 'refund'
        ? join.amount_column
          ? [join.amount_column]
          : []
        : props.relatedColumns?.[join.version_id] || []
    for (const field of fields) result.push(`${join.alias}.${field}`)
  }
  return result
}
const joinError = computed(() => {
  const joins = draft.value.joins || []
  if (new Set(joins.map((j) => j.version_id)).size !== joins.length)
    return '同一个关联版本只能配置一次。'
  if (new Set(joins.map((j) => j.alias)).size !== joins.length) return '关联字段前缀不能重复。'
  for (const [index, j] of joins.entries()) {
    if (!/^[A-Za-z][A-Za-z0-9_]{0,19}$/.test(j.alias))
      return '关联字段前缀须以英文字母开头，仅含字母、数字或下划线，最多20字符。'
    if (
      !availableBefore(index).includes(j.left_key) ||
      !(props.relatedColumns?.[j.version_id] || []).includes(j.right_key)
    )
      return '请选择当前主表及关联表中存在的匹配字段。'
    if (
      j.kind === 'refund' &&
      !(props.relatedColumns?.[j.version_id] || []).includes(j.amount_column || '')
    )
      return '请选择退款表中的金额字段。'
  }
  return ''
})
function addJoin() {
  const version = relatedOptions.value.find(
    (item) => !draft.value.joins?.some((join) => join.version_id === item.value),
  )
  if (!version) return
  const used = new Set(draft.value.joins?.map((join) => join.alias))
  let number = 1
  while (used.has(`table${number}`)) number++
  draft.value.joins!.push({
    version_id: version.value,
    alias: `table${number}`,
    kind: 'lookup',
    left_key: '',
    right_key: '',
    amount_column: null,
    refund_period_basis: 'order_date',
  })
}
</script>

<template>
  <form
    class="plan-grid"
    @submit.prevent="!disabled && !filterError && !joinError && emit('save', payload())"
  >
    <label
      >统计指标<NSelect
        v-model:value="draft.metric_kind"
        :options="metricOptions"
        :disabled="disabled"
    /></label>
    <label>报告指标名称<NInput v-model:value="draft.metric" :readonly="disabled" /></label>
    <label>币种<NInput v-model:value="draft.currency" :readonly="disabled" /></label>
    <label
      >日期字段<NSelect v-model:value="draft.date_column" :options="options" :disabled="disabled"
    /></label>
    <label
      >销售金额字段<NSelect
        v-model:value="draft.amount_column"
        :options="options"
        :disabled="disabled"
    /></label>
    <label
      >订单标识字段<NSelect
        v-model:value="draft.order_column"
        clearable
        :options="options"
        :disabled="disabled"
        placeholder="订单数、客单价必选"
    /></label>
    <label
      >退款金额字段<NSelect
        v-model:value="draft.refund_column"
        clearable
        :options="options"
        :disabled="disabled"
    /></label>
    <label
      >其他扣减字段<NSelect
        v-model:value="draft.subtract_columns"
        multiple
        clearable
        :options="options"
        :disabled="disabled"
    /></label>
    <label
      >分组字段（最多三个）<NSelect
        v-model:value="draft.dimension_columns"
        multiple
        :max="3"
        clearable
        :options="options"
        :disabled="disabled"
    /></label>
    <label
      >趋势粒度<NSelect
        v-model:value="draft.trend"
        :options="[
          { label: '不生成趋势', value: 'none' },
          { label: '按日', value: 'day' },
          { label: '按周', value: 'week' },
          { label: '按月', value: 'month' },
        ]"
        :disabled="disabled"
    /></label>
    <label class="span-two"
      >指标口径<NInput v-model:value="draft.definition" type="textarea" :readonly="disabled"
    /></label>
    <label
      >基期开始<input
        class="native-control"
        v-model="draft.baseline.start"
        type="date"
        required
        :readonly="disabled"
    /></label>
    <label
      >基期结束<input
        class="native-control"
        v-model="draft.baseline.end"
        type="date"
        required
        :readonly="disabled"
    /></label>
    <label
      >对比期开始<input
        class="native-control"
        v-model="draft.comparison.start"
        type="date"
        required
        :readonly="disabled"
    /></label>
    <label
      >对比期结束<input
        class="native-control"
        v-model="draft.comparison.end"
        type="date"
        required
        :readonly="disabled"
    /></label>
    <div class="span-two page-toolbar">
      <strong>过滤条件</strong><span class="grow" /><NButton
        v-if="!readonly"
        size="small"
        :disabled="disabled || filters.length >= 10"
        @click="filters.push({ column: '', values: '' })"
        >添加过滤</NButton
      >
    </div>
    <div v-for="(filter, index) in filters" :key="index" class="span-two plan-grid">
      <label
        >字段<NSelect v-model:value="filter.column" :options="options" :disabled="disabled"
      /></label>
      <label>允许值（逗号分隔）<NInput v-model:value="filter.values" :readonly="disabled" /></label>
      <NButton v-if="!readonly" size="small" :disabled="disabled" @click="filters.splice(index, 1)"
        >删除过滤</NButton
      >
    </div>
    <p v-if="filterError" class="span-two" role="alert">
      过滤字段和值不能为空，同一字段只能配置一次。
    </p>
    <div class="span-two page-toolbar">
      <strong>关联数据</strong><span class="grow" /><NButton
        v-if="!readonly && relatedOptions.length"
        size="small"
        :disabled="disabled || (draft.joins?.length || 0) >= relatedOptions.length"
        @click="addJoin"
        >添加关联</NButton
      >
    </div>
    <div v-for="(join, index) in draft.joins" :key="index" class="span-two plan-grid content-panel">
      <label
        >关联表<NSelect
          :value="join.version_id"
          @update:value="(value) => changeJoinVersion(index, value)"
          :options="relatedOptions"
          :disabled="disabled"
      /></label>
      <label
        >关联方式<NSelect
          v-model:value="join.kind"
          :options="[
            { label: '维度表（右表键唯一）', value: 'lookup' },
            { label: '退款表（按订单汇总）', value: 'refund' },
          ]"
          :disabled="disabled"
      /></label>
      <label
        >字段前缀<NInput
          v-model:value="join.alias"
          :readonly="disabled"
          placeholder="英文，如 product"
      /></label>
      <label
        >主表关联键<NSelect
          v-model:value="join.left_key"
          :options="availableBefore(index).map((value) => ({ label: value, value }))"
          :disabled="disabled"
      /></label>
      <label
        >关联表匹配键<NSelect
          v-model:value="join.right_key"
          :options="
            (relatedColumns?.[join.version_id] || []).map((value) => ({ label: value, value }))
          "
          :disabled="disabled"
      /></label>
      <label v-if="join.kind === 'refund'"
        >退款金额字段<NSelect
          v-model:value="join.amount_column"
          :options="
            (relatedColumns?.[join.version_id] || []).map((value) => ({ label: value, value }))
          "
          :disabled="disabled"
      /></label>
      <small v-if="join.kind === 'refund'" class="span-two"
        >退款先按订单汇总；当前按订单日期归属。</small
      >
      <NButton
        v-if="!readonly"
        size="small"
        :disabled="disabled"
        @click="draft.joins?.splice(index, 1)"
        >删除关联</NButton
      >
    </div>
    <p v-if="joinError" class="span-two" role="alert">{{ joinError }}</p>
    <label class="span-two"
      >分析限制<NInput
        :value="draft.limitations.join('\n')"
        type="textarea"
        :readonly="disabled"
        @update:value="(value) => (draft.limitations = value.split('\n').filter(Boolean))"
    /></label>
    <div v-if="!readonly" class="span-two">
      <NButton attr-type="submit" :disabled="filterError || !!joinError || disabled" :loading="busy"
        >保存计划修改</NButton
      >
    </div>
  </form>
</template>
