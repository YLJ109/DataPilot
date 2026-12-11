<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { NAlert, NButton, NCollapse, NCollapseItem, NInput, NSelect } from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import {
  applyCleaning,
  previewCleaning,
  type CleaningDateFormat,
  type CleaningOperation,
  type CleaningPreview,
  type VersionDetail,
} from './api'

const props = defineProps<{ datasetId: string; version: VersionDetail }>()
const emit = defineEmits<{ close: []; created: [version: VersionDetail] }>()
type Rule = {
  kind: CleaningOperation['kind']
  columns: string[]
  value: string
  inputFormat: CleaningDateFormat
}
const labels = {
  trim: '去除首尾空白',
  fill_empty: '填充空值',
  normalize_date: '统一日期格式',
  deduplicate: '删除重复记录',
}
const formats = [
  { label: '年-月-日（2026-12-11）', value: '%Y-%m-%d' },
  { label: '年/月/日（2026/12/11）', value: '%Y/%m/%d' },
  { label: '年月日（20261211）', value: '%Y%m%d' },
  { label: '日/月/年（11/12/2026）', value: '%d/%m/%Y' },
  { label: '月/日/年（12/11/2026）', value: '%m/%d/%Y' },
]
const rules = ref<Rule[]>([{ kind: 'trim', columns: [], value: '', inputFormat: '%Y-%m-%d' }])
const preview = ref<CleaningPreview | null>(null)
const previewOperations = ref<CleaningOperation[]>([])
const busy = ref<'preview' | 'apply' | null>(null)
const error = ref('')
let key = crypto.randomUUID()
let revision = 0
let controller: AbortController | undefined
let alive = true
function invalidate() {
  revision++
  controller?.abort()
  preview.value = null
  previewOperations.value = []
  busy.value = null
  error.value = ''
  key = crypto.randomUUID()
}
watch(rules, invalidate, { deep: true, flush: 'sync' })
watch(() => props.version.id, invalidate)
function addRule() {
  if (rules.value.length < 20)
    rules.value.push({ kind: 'trim', columns: [], value: '', inputFormat: '%Y-%m-%d' })
}
function operations(): CleaningOperation[] {
  return rules.value.map((rule, index) => {
    if (rule.kind === 'deduplicate')
      return { kind: 'deduplicate', subset: rule.columns.length ? [...rule.columns] : null }
    if (!rule.columns.length) throw new Error(`请选择第 ${index + 1} 条规则的字段`)
    if (rule.kind === 'fill_empty') {
      return { kind: 'fill_empty', columns: [...rule.columns], value: rule.value }
    }
    if (rule.kind === 'normalize_date')
      return { kind: 'normalize_date', columns: [...rule.columns], input_format: rule.inputFormat }
    return { kind: 'trim', columns: [...rule.columns] }
  })
}
async function inspect() {
  if (busy.value) return
  const current = ++revision
  controller?.abort()
  const request = new AbortController()
  controller = request
  error.value = ''
  preview.value = null
  try {
    const selected = operations()
    busy.value = 'preview'
    const result = await previewCleaning(
      props.datasetId,
      props.version.id,
      selected,
      request.signal,
    )
    if (alive && current === revision) {
      preview.value = result
      previewOperations.value = selected
    }
  } catch (reason) {
    if (alive && current === revision && !request.signal.aborted)
      error.value = reason instanceof Error ? reason.message : '清洗预览失败'
  } finally {
    if (alive && current === revision) busy.value = null
  }
}
async function confirm() {
  if (busy.value || !preview.value) return
  const current = ++revision
  controller?.abort()
  controller = new AbortController()
  busy.value = 'apply'
  error.value = ''
  try {
    const result = await applyCleaning(
      props.datasetId,
      props.version.id,
      previewOperations.value,
      preview.value.preview_token,
      key,
      controller.signal,
    )
    if (alive && current === revision) emit('created', result)
  } catch (reason) {
    if (alive && current === revision && !controller.signal.aborted)
      error.value = reason instanceof Error ? reason.message : '新版本创建失败，请重试'
  } finally {
    if (alive && current === revision) busy.value = null
  }
}
onBeforeUnmount(() => {
  alive = false
  revision++
  controller?.abort()
})
</script>

<template>
  <AppModal
    :show="true"
    :title="`清洗数据 · V${version.version_no}`"
    :width="820"
    :busy="!!busy"
    @update:show="emit('close')"
  >
    <p class="cleaning-intro">规则按顺序执行。预览不会保存；确认后创建新版本，原版本保持不变。</p>
    <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
    <ol class="cleaning-rules">
      <li v-for="(rule, index) in rules" :key="index" class="cleaning-rule">
        <div class="cleaning-rule-head">
          <strong>规则 {{ index + 1 }}</strong
          ><span class="grow" /><NButton
            text
            size="small"
            :disabled="!!busy || rules.length === 1"
            @click="rules.splice(index, 1)"
            >移除规则</NButton
          >
        </div>
        <div class="form-columns">
          <label
            >操作<NSelect
              v-model:value="rule.kind"
              :disabled="!!busy"
              :options="Object.entries(labels).map(([value, label]) => ({ value, label }))"
          /></label>
          <label
            >{{ rule.kind === 'deduplicate' ? '去重字段（留空按整行）' : '处理字段'
            }}<NSelect
              v-model:value="rule.columns"
              multiple
              filterable
              clearable
              :disabled="!!busy"
              :options="(version.profile?.columns || []).map((value) => ({ label: value, value }))"
              :placeholder="rule.kind === 'deduplicate' ? '全部字段' : '选择字段'"
          /></label>
        </div>
        <label v-if="rule.kind === 'fill_empty'"
          >填充值<NInput
            v-model:value="rule.value"
            :disabled="!!busy"
            placeholder="仅填充空白或缺失值，保留已有的 0"
            :input-props="{ 'aria-label': `规则${index + 1}填充值` }"
        /></label>
        <label v-if="rule.kind === 'normalize_date'"
          >原日期格式<NSelect
            v-model:value="rule.inputFormat"
            :disabled="!!busy"
            :options="formats"
        /></label>
        <p v-if="rule.kind === 'normalize_date'" class="muted">
          统一为年-月-日；不能按所选格式解析的日期会提示错误，不自动猜测。
        </p>
        <p v-if="rule.kind === 'deduplicate'" class="muted">
          保留每组首次出现的记录，其余重复记录从新版本中移除。
        </p>
      </li>
    </ol>
    <NButton :disabled="!!busy || rules.length >= 20" @click="addRule"
      >添加规则（{{ rules.length }} / 20）</NButton
    >
    <section v-if="preview" class="cleaning-preview" aria-label="清洗预览">
      <h3>预览结果</h3>
      <p>
        {{ preview.input_rows }} → {{ preview.output_rows }} 行 · 单元格修改
        {{ preview.changed_cells }} 次 · 移除 {{ preview.removed_rows }} 行
      </p>
      <ol>
        <li v-for="(count, index) in preview.operation_counts" :key="index">
          {{ labels[count.kind] }}：{{ count.kind === 'deduplicate' ? '移除行数' : '修改次数' }}
          {{ count.affected }}
        </li>
      </ol>
      <NCollapse
        ><NCollapseItem title="查看原版本样本" name="before"
          ><div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th v-for="column in version.profile?.columns || []" :key="column">
                    {{ column }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, index) in version.profile?.preview || []" :key="index">
                  <td v-for="column in version.profile?.columns || []" :key="column">
                    {{ row[column] === '' ? '—' : row[column] }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div></NCollapseItem
        ></NCollapse
      >
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th v-for="column in preview.columns" :key="column">{{ column }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in preview.preview" :key="index">
              <td v-for="column in preview.columns" :key="column">
                {{ row[column] === '' ? '—' : row[column] }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="muted">仅展示部分结果行；修改规则后需要重新预览。</p>
    </section>
    <template #footer
      ><NButton :disabled="!!busy" @click="emit('close')">取消</NButton
      ><NButton :loading="busy === 'preview'" :disabled="!!busy" @click="inspect"
        >预览清洗结果</NButton
      ><NButton
        type="primary"
        :disabled="!preview || !!busy"
        :loading="busy === 'apply'"
        @click="confirm"
        >创建新版本</NButton
      ></template
    >
  </AppModal>
</template>

<style scoped>
.cleaning-intro {
  margin: 0 0 16px;
  color: var(--ink-3);
}
.cleaning-rules {
  list-style: none;
  padding: 0;
  margin: 16px 0;
  display: grid;
  gap: 12px;
}
.cleaning-rule {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 16px;
  display: grid;
  gap: 12px;
}
.cleaning-rule-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.cleaning-rule label {
  display: flex;
  flex-direction: column;
  gap: 7px;
  font-size: 13px;
}
.cleaning-rule p,
.cleaning-preview p {
  margin: 0;
  font-size: 12px;
  line-height: 1.7;
}
.cleaning-preview {
  margin-top: 20px;
  display: grid;
  gap: 12px;
}
.cleaning-preview h3 {
  margin: 0;
  font-size: 14px;
}
.cleaning-preview ol {
  margin: 0;
  padding-left: 20px;
  font-size: 12px;
  color: var(--ink-3);
}
</style>
