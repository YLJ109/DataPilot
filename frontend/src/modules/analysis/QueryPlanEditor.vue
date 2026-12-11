<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { NInput, NButton, NAlert } from 'naive-ui'
import type { SourceQueryPlan } from './api'
const props = defineProps<{ plan: SourceQueryPlan; busy: boolean }>()
const emit = defineEmits<{ save: [SourceQueryPlan]; dirty: [boolean] }>()
const copy = (p: SourceQueryPlan) => JSON.parse(JSON.stringify(p)) as SourceQueryPlan
const draft = ref(copy(props.plan))
watch(
  () => props.plan,
  (p) => (draft.value = copy(p)),
  { deep: true },
)
const limitsText = computed({
  get: () => draft.value.limitations.join('\n'),
  set: (value: string) =>
    (draft.value.limitations = value
      .split('\n')
      .filter((item) => item.trim())
      .slice(0, 20)),
})
const dirty = computed(() => JSON.stringify(draft.value) !== JSON.stringify(props.plan))
watch(dirty, (v) => emit('dirty', v), { immediate: true })
function save() {
  emit('save', copy(draft.value))
}
</script>
<template>
  <div class="form-stack">
    <NAlert type="info"
      >确认后仅执行允许表范围的只读查询，结果保存为新数据快照；解析完成后还需确认分析计划。</NAlert
    >
    <p class="muted">
      查询表：{{ draft.tables.map((t) => `${t.schema_name}.${t.table_name}`).join('、') }}
    </p>
    <label
      >查询目的<NInput v-model:value="draft.definition" :maxlength="2000" :disabled="busy" /></label
    ><label
      >智能体生成的 SQL<NInput
        v-model:value="draft.sql"
        :maxlength="12000"
        type="textarea"
        :autosize="{ minRows: 8, maxRows: 18 }"
        :disabled="busy"
        :input-props="{ 'aria-label': '只读查询 SQL' }"
    /></label>
    <label
      >查询限制（每行一项，最多 20 项）<NInput
        v-model:value="limitsText"
        type="textarea"
        :disabled="busy"
        :autosize="{ minRows: 2, maxRows: 5 }"
    /></label>
    <ul v-if="draft.limitations.length" class="muted">
      <li v-for="item in draft.limitations" :key="item">{{ item }}</li>
    </ul>
    <NButton
      type="primary"
      :disabled="!dirty || !draft.sql.trim() || !draft.definition.trim() || busy"
      @click="save"
      >保存查询修改</NButton
    >
  </div>
</template>
