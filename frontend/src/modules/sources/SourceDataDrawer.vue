<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { NAlert, NButton, NDrawer, NDrawerContent, NInputNumber, NSelect } from 'naive-ui'
import { listDatasets, type DatasetItem } from '@/modules/datasets/api'
import {
  importSource,
  listSourceTables,
  previewSource,
  type Source,
  type SourcePreview,
  type SourceTable,
} from './api'
const props = defineProps<{ source: Source }>()
const emit = defineEmits<{ close: [] }>()
const tables = ref<SourceTable[]>([])
const selected = ref<number | null>(null)
const table = computed(() =>
  selected.value === null ? null : tables.value[selected.value] || null,
)
const preview = ref<SourcePreview | null>(null)
const limit = ref(20)
const error = ref('')
const busy = ref(false)
const importing = ref(false)
const imported = ref(false)
const datasets = ref<DatasetItem[]>([])
const datasetId = ref<string | null>(null)
let revision = 0
let searchRevision = 0
let alive = true
let controller: AbortController | undefined
async function findDatasets(q = '') {
  const current = ++searchRevision
  try {
    const result = await listDatasets({ q, status: '', sort: 'recent', page: 1, page_size: 50 })
    if (alive && current === searchRevision) {
      const kept = datasets.value.filter((item) => item.id === datasetId.value)
      datasets.value = [
        ...new Map([...kept, ...result.items].map((item) => [item.id, item])).values(),
      ]
    }
  } catch (reason) {
    if (alive && current === searchRevision)
      error.value = reason instanceof Error ? reason.message : '数据集读取失败'
  }
}
async function loadPreview() {
  const current = ++revision
  controller?.abort()
  controller = new AbortController()
  preview.value = null
  imported.value = false
  error.value = ''
  if (!table.value) {
    busy.value = false
    return
  }
  busy.value = true
  try {
    const data = await previewSource(props.source.id, table.value, limit.value, controller.signal)
    if (alive && current === revision) preview.value = data
  } catch (reason) {
    if (alive && current === revision && !controller.signal.aborted)
      error.value = reason instanceof Error ? reason.message : '表预览失败'
  } finally {
    if (alive && current === revision) busy.value = false
  }
}
async function loadTables() {
  const current = ++revision
  controller?.abort()
  controller = new AbortController()
  busy.value = true
  error.value = ''
  try {
    const data = await listSourceTables(props.source.id, controller.signal)
    if (!alive || current !== revision) return
    tables.value = data
    selected.value = data.length ? 0 : null
  } catch (reason) {
    if (alive && current === revision && !controller.signal.aborted)
      error.value = reason instanceof Error ? reason.message : '表结构读取失败'
  } finally {
    if (alive && current === revision) busy.value = false
  }
}
async function importData() {
  if (!table.value || !datasetId.value || importing.value) return
  importing.value = true
  error.value = ''
  imported.value = false
  try {
    await importSource(props.source.id, table.value, datasetId.value)
    if (alive) imported.value = true
  } catch (reason) {
    if (alive) error.value = reason instanceof Error ? reason.message : '导入失败'
  } finally {
    if (alive) importing.value = false
  }
}
watch(selected, loadPreview)
void loadTables()
void findDatasets()
onBeforeUnmount(() => {
  alive = false
  revision++
  searchRevision++
  controller?.abort()
})
</script>
<template>
  <NDrawer
    :show="true"
    width="min(860px, calc(100vw - 32px))"
    :mask-closable="!importing"
    :close-on-esc="!importing"
    @update:show="emit('close')"
    ><NDrawerContent :title="source.name" :closable="!importing">
      <div class="source-data-stack">
        <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
        <NAlert v-if="imported" type="success"
          >数据已导入为新版本，等待解析后可分析。<RouterLink to="/datasets"
            >前往数据集</RouterLink
          ></NAlert
        >
        <div class="source-preview-toolbar">
          <NSelect
            v-model:value="selected"
            :disabled="busy || importing"
            placeholder="选择允许读取的表"
            :options="
              tables.map((item, index) => ({
                label: `${item.schema_name}.${item.table_name}`,
                value: index,
              }))
            "
          /><NInputNumber
            v-model:value="limit"
            :disabled="busy || importing"
            :min="1"
            :max="100"
            :show-button="false"
          /><NButton :loading="busy" :disabled="!table || importing" @click="loadPreview"
            >刷新预览</NButton
          >
        </div>
        <p v-if="busy" role="status">正在读取数据…</p>
        <p v-else-if="!tables.length && !error" class="empty-state">
          没有可读取的允许表，请核对连接权限与表配置。
        </p>
        <template v-if="preview"
          ><p class="resource-summary">
            预览上限 {{ preview.limit }} 行{{
              preview.truncated ? ' · 结果已截断' : ''
            }}，不会修改源库。
          </p>
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th v-for="column in preview.columns" :key="column.column_name">
                    {{ column.column_name }}<small>{{ column.data_type }}</small>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, index) in preview.rows" :key="index">
                  <td v-for="column in preview.columns" :key="column.column_name">
                    {{ row[column.column_name] ?? '—' }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="!preview.rows.length" class="empty-state">该表当前没有记录。</p></template
        >
        <section class="source-import-section">
          <h3>导入数据快照</h3>
          <label
            >目标数据集<NSelect
              v-model:value="datasetId"
              filterable
              remote
              :disabled="importing"
              :options="datasets.map((item) => ({ label: item.name, value: item.id }))"
              placeholder="选择已有数据集"
              @search="findDatasets"
          /></label>
          <p class="muted">
            确认后新增一个数据版本，不覆盖已有版本。尚无目标时可先<RouterLink to="/datasets"
              >创建数据集</RouterLink
            >。
          </p>
          <NButton
            type="primary"
            :disabled="!table || !datasetId || busy"
            :loading="importing"
            @click="importData"
            >导入为新版本</NButton
          >
        </section>
      </div>
      <template #footer
        ><NButton :disabled="importing" @click="emit('close')">关闭</NButton></template
      >
    </NDrawerContent></NDrawer
  >
</template>
<style scoped>
.source-data-stack {
  display: grid;
  gap: 16px;
}
.source-preview-toolbar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 90px auto;
  gap: 8px;
}
.data-table th small {
  display: block;
  font-weight: 400;
  color: var(--ink-3);
  font-size: 11px;
}
.source-import-section {
  border-top: 1px solid var(--line);
  padding-top: 20px;
  display: grid;
  gap: 12px;
}
.source-import-section h3,
.source-import-section p {
  margin: 0;
}
.source-import-section h3 {
  font-size: 14px;
}
.source-import-section p {
  font-size: 12px;
}
.source-import-section label {
  display: grid;
  gap: 7px;
}
.source-import-section > .n-button {
  justify-self: start;
}
</style>
