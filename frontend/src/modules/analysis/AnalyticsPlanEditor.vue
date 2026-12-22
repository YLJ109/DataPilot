<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton, NSelect, NInputNumber, NAlert } from 'naive-ui'
import { analyticsMethodLabel, type AnalyticsPlan } from './api'
const props = defineProps<{ plan: AnalyticsPlan; columns: string[]; busy: boolean }>()
const emit = defineEmits<{ save: [AnalyticsPlan]; dirty: [boolean] }>()
const draft = ref<AnalyticsPlan>(JSON.parse(JSON.stringify(props.plan)) as AnalyticsPlan)
watch(
  () => props.plan,
  (p) => {
    draft.value = JSON.parse(JSON.stringify(p)) as AnalyticsPlan
  },
  { deep: true },
)
const dirty = computed(() => JSON.stringify(draft.value) !== JSON.stringify(props.plan))
watch(dirty, (v) => emit('dirty', v), { immediate: true })
const options = computed(() => props.columns.map((value) => ({ label: value, value })))
const valid = computed(() => {
  const p = draft.value.parameters
  switch (draft.value.operation) {
    case 'group_sum':
      return (
        !!p.group_column &&
        !!p.value_column &&
        p.group_column !== p.value_column &&
        props.columns.includes(p.group_column) &&
        props.columns.includes(p.value_column)
      )
    case 'describe':
      return !p.columns?.some((c) => !props.columns.includes(c))
    case 'correlation':
      return !!p.x_column && !!p.y_column && p.x_column !== p.y_column
    case 'anomalies':
      return !!p.column
    case 'forecast':
      return (
        !!p.date_column &&
        !!p.value_column &&
        !!p.frequency &&
        !!p.horizon &&
        p.horizon >= 1 &&
        p.horizon <= 12
      )
  }
  return false
})
function save() {
  emit('save', JSON.parse(JSON.stringify(draft.value)) as AnalyticsPlan)
}
const frequencies = [
  { label: '日', value: 'day' },
  { label: '周', value: 'week' },
  { label: '月', value: 'month' },
]
</script>
<template>
  <section class="analytics-plan-editor">
    <h3>{{ analyticsMethodLabel[draft.operation] }}</h3>
    <template v-if="draft.operation === 'group_sum'">
      <label
        >分组字段<NSelect
          v-model:value="draft.parameters.group_column"
          :options="options"
          :disabled="busy"
      /></label>
      <label
        >求和字段<NSelect
          v-model:value="draft.parameters.value_column"
          :options="options"
          :disabled="busy"
      /></label>
      <label
        >合计排序<NSelect
          v-model:value="draft.parameters.order"
          :options="[
            { label: '降序', value: 'desc' },
            { label: '升序', value: 'asc' },
          ]"
          :disabled="busy"
      /></label>
    </template>
    <label v-else-if="draft.operation === 'describe'"
      >分析哪些字段（不选则分析全部适用字段）<NSelect
        v-model:value="draft.parameters.columns"
        :options="options"
        multiple
        clearable
        :disabled="busy" /></label
    ><template v-else-if="draft.operation === 'correlation'"
      ><label
        >X 字段<NSelect
          v-model:value="draft.parameters.x_column"
          :options="options"
          :disabled="busy" /></label
      ><label
        >Y 字段<NSelect
          v-model:value="draft.parameters.y_column"
          :options="options"
          :disabled="busy"
      /></label>
      <p class="muted">Pearson 系数只描述相关关系，不代表因果。</p></template
    ><label v-else-if="draft.operation === 'anomalies'"
      >检测字段<NSelect
        v-model:value="draft.parameters.column"
        :options="options"
        :disabled="busy" /></label
    ><template v-else
      ><label
        >日期字段<NSelect
          v-model:value="draft.parameters.date_column"
          :options="options"
          :disabled="busy" /></label
      ><label
        >数值字段<NSelect
          v-model:value="draft.parameters.value_column"
          :options="options"
          :disabled="busy" /></label
      ><label
        >汇总粒度<NSelect
          v-model:value="draft.parameters.frequency"
          :options="frequencies"
          :disabled="busy" /></label
      ><label
        >预测期数<NInputNumber
          v-model:value="draft.parameters.horizon"
          :min="1"
          :max="12"
          :precision="0"
          :disabled="busy"
      /></label>
      <p class="muted">需要至少 8 个连续期间；不自动补零，不保证预测准确。</p></template
    ><NAlert v-if="!valid" type="warning">请完整选择有效字段与参数。</NAlert>
    <ul v-if="draft.limitations.length" class="muted">
      <li v-for="item in draft.limitations" :key="item">{{ item }}</li>
    </ul>
    <NButton type="primary" :disabled="!dirty || !valid || busy" @click="save"
      >保存计划修改</NButton
    >
  </section>
</template>
<style scoped>
.analytics-plan-editor {
  display: grid;
  gap: 16px;
}
.analytics-plan-editor h3 {
  margin: 0;
}
.analytics-plan-editor label {
  display: grid;
  gap: 8px;
  font-size: 13px;
}
.analytics-plan-editor ul {
  padding-left: 20px;
  line-height: 1.8;
}
.analytics-plan-editor > .n-button {
  justify-self: end;
}
</style>
