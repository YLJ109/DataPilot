<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { NAlert, NButton, NModal, NPagination } from 'naive-ui'
import AppIcon from '@/shared/ui/AppIcon.vue'
import DatasetCleanDialog from './DatasetCleanDialog.vue'
import { ApiError } from '@/shared/errors'
import {
  getVersion,
  listVersions,
  uploadVersion,
  downloadVersion,
  retryVersion,
  statusLabel,
  type DatasetItem,
  type Version,
  type VersionDetail,
} from './api'

const props = defineProps<{ dataset: DatasetItem }>()
const emit = defineEmits<{ changed: []; rename: []; delete: []; unauthorized: [] }>()
const versions = ref<Version[]>([])
const total = ref(0)
const page = ref(1)
const selected = ref<string>('')
const detail = ref<VersionDetail | null>(null)
const numericColumns = computed(
  () =>
    new Set(
      detail.value?.profile?.column_profiles
        ?.filter((column) => column.inferred_type === 'number')
        .map((column) => column.name),
    ),
)
const loading = ref(true)
const detailLoading = ref(false)
const message = ref('')
const busy = ref(false)
const uploading = ref(false)
const file = ref<File | null>(null)
const input = ref<HTMLInputElement>()
const uploadOpen = ref(false)
const cleanOpen = ref(false)
async function cleaned(version: VersionDetail) {
  cleanOpen.value = false
  page.value = 1
  selected.value = version.id
  await load()
  emit('changed')
}
function closeUpload() {
  if (busy.value) return
  uploadOpen.value = false
}
const progress = ref<number | null>(null)
const tab = ref<'preview' | 'quality'>('preview')
let alive = true
let listRevision = 0
let detailRevision = 0
let uploadController: AbortController | undefined
let listController: AbortController | undefined
let detailController: AbortController | undefined
let timer: ReturnType<typeof setInterval> | undefined
let polling = false
const pending = computed(() =>
  versions.value.some((item) => item.status === 'uploaded' || item.status === 'processing'),
)
function fail(error: unknown) {
  if (!alive || (error instanceof ApiError && error.code === 'request_cancelled')) return
  message.value = error instanceof Error ? error.message : '请求失败，请重试'
  if (error instanceof ApiError && error.status === 401) emit('unauthorized')
}
async function showVersion(id: string, quiet = false) {
  const current = ++detailRevision
  detailController?.abort()
  detailController = new AbortController()
  if (!quiet) {
    detail.value = null
    detailLoading.value = true
  }
  try {
    const result = await getVersion(props.dataset.id, id, detailController.signal)
    if (alive && current === detailRevision) detail.value = result
  } catch (error) {
    if (current === detailRevision) fail(error)
  } finally {
    if (alive && current === detailRevision) detailLoading.value = false
  }
}
async function load(quiet = false) {
  const current = ++listRevision
  listController?.abort()
  listController = new AbortController()
  if (!quiet) {
    loading.value = true
    message.value = ''
  }
  try {
    const result = await listVersions(props.dataset.id, page.value, listController.signal)
    if (!alive || current !== listRevision) return
    const previous = versions.value.map((item) => `${item.id}:${item.status}`).join()
    versions.value = result.items
    total.value = result.total
    if (!result.items.some((item) => item.id === selected.value))
      selected.value = result.items[0]?.id || ''
    if (selected.value) await showVersion(selected.value, quiet)
    else detail.value = null
    if (previous !== result.items.map((item) => `${item.id}:${item.status}`).join()) emit('changed')
  } catch (error) {
    if (current === listRevision) fail(error)
  } finally {
    if (alive && current === listRevision) loading.value = false
  }
}
function choose(event: Event) {
  const chosen = (event.target as HTMLInputElement).files?.[0]
  message.value = ''
  file.value = null
  if (!chosen) return
  if (!/\.(csv|xlsx)$/i.test(chosen.name)) {
    message.value = '请选择 CSV 或 XLSX 文件'
    return
  }
  if (chosen.size === 0 || chosen.size > 10 * 1024 * 1024) {
    message.value = '文件不能为空，且不能超过 10 MiB'
    return
  }
  file.value = chosen
}
async function upload() {
  if (!file.value || busy.value) return
  busy.value = true
  uploading.value = true
  message.value = ''
  progress.value = null
  uploadController = new AbortController()
  try {
    const result = await uploadVersion(
      props.dataset.id,
      file.value,
      uploadController.signal,
      (value) => {
        if (alive) progress.value = value
      },
    )
    if (!alive) return
    file.value = null
    if (input.value) input.value.value = ''
    page.value = 1
    selected.value = result.id
    uploadOpen.value = false
    await load()
    emit('changed')
  } catch (error) {
    if (alive && error instanceof ApiError && error.code === 'request_cancelled')
      message.value = '已停止等待上传结果，请刷新核对是否已生成版本'
    else fail(error)
  } finally {
    if (alive) {
      busy.value = false
      uploading.value = false
    }
  }
}
async function download() {
  if (!detail.value || busy.value) return
  busy.value = true
  message.value = ''
  try {
    await downloadVersion(props.dataset.id, detail.value)
  } catch (error) {
    fail(error)
  } finally {
    if (alive) busy.value = false
  }
}
async function retry() {
  if (!detail.value || busy.value) return
  busy.value = true
  message.value = ''
  try {
    await retryVersion(props.dataset.id, detail.value.id)
    if (alive) {
      await load()
      emit('changed')
    }
  } catch (error) {
    fail(error)
  } finally {
    if (alive) busy.value = false
  }
}
async function changePage(value: number) {
  page.value = value
  selected.value = ''
  await load()
}
onMounted(() => {
  void load()
  timer = setInterval(async () => {
    if (!alive || document.hidden || busy.value || polling || !pending.value) return
    polling = true
    try {
      await load(true)
    } finally {
      polling = false
    }
  }, 3000)
})
onBeforeUnmount(() => {
  alive = false
  clearInterval(timer)
  listController?.abort()
  detailController?.abort()
  uploadController?.abort()
})
</script>

<template>
  <section class="dataset-panel detail-panel" aria-label="数据集详情">
    <div class="detail-toolbar">
      <div class="detail-tabs" role="group" aria-label="数据视图">
        <button
          class="native-button"
          :aria-pressed="tab === 'preview'"
          :disabled="detailLoading || detail?.status !== 'ready' || !detail?.profile"
          @click="tab = 'preview'"
        >
          数据预览
        </button>
        <button
          class="native-button"
          :aria-pressed="tab === 'quality'"
          :disabled="detailLoading || detail?.status !== 'ready' || !detail?.profile"
          @click="tab = 'quality'"
        >
          字段质量
        </button>
      </div>
      <select
        class="native-control"
        v-if="versions.length > 1"
        id="version-select"
        v-model="selected"
        aria-label="当前版本"
        @change="showVersion(selected)"
      >
        <option v-for="version in versions" :key="version.id" :value="version.id">
          V{{ version.version_no }} · {{ statusLabel[version.status] }}
        </option>
      </select>
      <span v-else-if="versions[0]" class="version-label" aria-label="当前版本"
        >V{{ versions[0].version_no }} · {{ statusLabel[versions[0].status] }}</span
      >
      <span v-else class="muted">暂无版本</span>
      <span v-if="detail?.profile" class="compact-count"
        >{{ detail.profile.row_count.toLocaleString() }} 行 ·
        {{ detail.profile.columns.length }} 列</span
      >
      <div class="detail-actions">
        <NButton
          quaternary
          circle
          size="small"
          aria-label="刷新版本"
          title="刷新版本"
          :disabled="loading || busy"
          @click="load()"
        >
          <template #icon><AppIcon name="refresh" /></template>
        </NButton>
        <NButton
          quaternary
          circle
          size="small"
          aria-label="下载原文件"
          title="下载原文件"
          :disabled="busy || !detail"
          @click="download"
        >
          <template #icon><AppIcon name="download" /></template>
        </NButton>
        <NButton
          quaternary
          circle
          size="small"
          aria-label="重命名"
          title="重命名"
          :disabled="busy"
          @click="emit('rename')"
        >
          <template #icon><AppIcon name="edit" /></template>
        </NButton>
        <NButton
          quaternary
          circle
          size="small"
          class="delete-action"
          aria-label="删除"
          title="删除"
          :disabled="busy || versions.some((v) => v.status === 'processing')"
          @click="emit('delete')"
        >
          <template #icon><AppIcon name="trash" /></template>
        </NButton>
        <RouterLink
          v-if="detail?.status === 'ready' && !detailLoading"
          :to="{
            path: '/analysis',
            query: { dataset: dataset.id, version: detail.id, name: dataset.name },
          }"
          >用这份数据提问</RouterLink
        >
        <NButton class="upload-trigger" secondary :disabled="busy" @click="uploadOpen = true">
          <template #icon><AppIcon name="upload" /></template>
          上传版本
        </NButton>
      </div>
    </div>
    <NModal
      :show="uploadOpen"
      :mask-closable="!busy"
      :close-on-esc="!busy"
      @update:show="closeUpload"
    >
      <div class="upload-dialog" role="dialog" aria-modal="true" aria-labelledby="upload-title">
        <form class="upload-form" @submit.prevent="upload">
          <h2 id="upload-title">上传新版本</h2>
          <label class="file-picker" for="dataset-file"
            ><AppIcon name="file" /> 选择文件<input
              class="native-control"
              id="dataset-file"
              ref="input"
              type="file"
              accept=".csv,.xlsx"
              :disabled="busy"
              @change="choose"
          /></label>
          <span class="upload-name" :title="file?.name">{{
            file?.name || 'CSV / XLSX，最大 10 MiB'
          }}</span>
          <NAlert v-if="message" type="error" class="upload-error">{{ message }}</NAlert>
          <NButton secondary :disabled="busy" @click="closeUpload">取消</NButton>
          <NButton attr-type="submit" type="primary" :loading="busy" :disabled="!file">
            <template #icon><AppIcon name="upload" /></template>
            {{ uploading ? (progress === null ? '上传中…' : `上传中 ${progress}%`) : '上传新版本' }}
          </NButton>
          <NButton v-if="uploading" secondary @click="uploadController?.abort()">
            取消等待
          </NButton>
        </form>
      </div>
    </NModal>
    <p v-if="message" role="alert" class="notice error detail-notice">{{ message }}</p>
    <div v-if="loading" role="status" class="section-empty">正在读取版本…</div>
    <div v-else-if="!versions.length" class="section-empty">
      <strong>还没有数据版本</strong><br />选择文件并上传。<br /><button
        v-if="message"
        type="button"
        class="native-button text-button"
        @click="load()"
      >
        重试
      </button>
    </div>
    <template v-else>
      <div v-if="total > 20" class="pager">
        <NPagination
          :page="page"
          :page-count="Math.ceil(total / 20)"
          :page-slot="5"
          size="small"
          @update:page="changePage"
        />
      </div>
      <div v-if="detailLoading" role="status" class="section-empty">正在读取解析结果…</div>
      <template v-else-if="detail">
        <div v-if="detail.status === 'failed'" class="parse-failure">
          <p role="alert">{{ detail.error_message || '解析失败' }}</p>
          <button class="native-button secondary" :disabled="busy" @click="retry">重新解析</button>
        </div>
        <p v-else-if="detail.status !== 'ready'" role="status" class="section-empty">
          {{ detail.status === 'uploaded' ? '文件已接收，等待解析' : '正在解析文件，请稍候…' }}
        </p>
        <template v-else-if="detail.profile">
          <div
            class="data-table-wrap"
            tabindex="0"
            :aria-label="tab === 'preview' ? '数据预览表' : '字段质量表'"
          >
            <table v-if="tab === 'preview'" class="data-table">
              <thead>
                <tr>
                  <th scope="col">行</th>
                  <th
                    v-for="column in detail.profile.columns"
                    :key="column"
                    :class="{ 'numeric-cell': numericColumns.has(column) }"
                    scope="col"
                  >
                    {{ column }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, index) in detail.profile.preview" :key="index">
                  <td class="muted">{{ index + 1 }}</td>
                  <td
                    v-for="column in detail.profile.columns"
                    :key="column"
                    :class="{ 'numeric-cell': numericColumns.has(column) }"
                  >
                    {{ row[column] || '—' }}
                  </td>
                </tr>
              </tbody>
            </table>
            <table v-else class="data-table quality-table">
              <thead>
                <tr>
                  <th scope="col">字段</th>
                  <th scope="col">推断类型</th>
                  <th scope="col">缺失数</th>
                  <th scope="col">缺失率</th>
                  <th scope="col">唯一值 / 重复值</th>
                  <th scope="col">最小值 / 最早日期</th>
                  <th scope="col">最大值</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="column in detail.profile.columns" :key="column">
                  <td>{{ column }}</td>
                  <td>
                    {{
                      detail.profile.column_profiles?.find((c) => c.name === column)
                        ?.inferred_type === 'number'
                        ? '数值'
                        : detail.profile.column_profiles?.find((c) => c.name === column)
                              ?.inferred_type === 'date'
                          ? '日期'
                          : '文本'
                    }}
                  </td>
                  <td>{{ detail.profile.missing_count[column] || 0 }}</td>
                  <td>
                    {{
                      (
                        ((detail.profile.missing_count[column] || 0) /
                          Math.max(1, detail.profile.row_count)) *
                        100
                      ).toFixed(1)
                    }}%
                  </td>
                  <td>
                    {{
                      detail.profile.column_profiles?.find((c) => c.name === column)
                        ?.unique_count ?? '未完整统计'
                    }}
                    /
                    {{
                      detail.profile.column_profiles?.find((c) => c.name === column)
                        ?.duplicate_count ?? '—'
                    }}
                  </td>
                  <td>
                    {{
                      detail.profile.column_profiles?.find((c) => c.name === column)?.date_min ??
                      detail.profile.column_profiles?.find((c) => c.name === column)?.min ??
                      '—'
                    }}
                  </td>
                  <td>
                    {{
                      detail.profile.column_profiles?.find((c) => c.name === column)?.date_max ??
                      detail.profile.column_profiles?.find((c) => c.name === column)?.max ??
                      '—'
                    }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="tab === 'quality'" class="preview-note quality-summary">
            <span v-if="detail.profile.duplicate_rows !== undefined"
              >重复记录 {{ detail.profile.duplicate_rows }} 行；候选唯一键：{{
                detail.profile.candidate_keys?.join('、') || '无'
              }}。候选键仍需按业务粒度确认。</span
            >
            <span v-else>清洗结果创建新版本，原版本保持不变。</span>
            <NButton size="small" secondary @click="cleanOpen = true">清洗数据</NButton>
          </div>
          <p class="preview-note">
            {{
              tab === 'preview'
                ? `共 ${detail.profile.row_count} 行 · 预览 ${detail.profile.preview.length} 行 · 单格最多 200 字符`
                : `缺失率按全部 ${detail.profile.row_count} 行计算`
            }}
          </p>
        </template>
      </template>
    </template>
    <DatasetCleanDialog
      v-if="cleanOpen && detail?.status === 'ready' && detail.profile"
      :dataset-id="dataset.id"
      :version="detail"
      @close="cleanOpen = false"
      @created="cleaned"
    />
  </section>
</template>

<style scoped>
.detail-panel {
  min-width: 0;
  display: flex;
  flex-direction: column;
  max-height: calc(100dvh - 180px);
  min-height: 0;
  overflow: hidden;
}
.detail-panel .pager {
  flex: 0 0 auto;
  border-bottom: 1px solid var(--divider);
}
.detail-panel .data-table-wrap {
  flex: 0 1 auto;
  min-height: 0;
}
.detail-panel > .section-empty,
.detail-panel > .detail-notice,
.detail-panel > .parse-failure {
  flex: 0 0 auto;
}
.detail-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 16px;
  min-height: 56px;
  flex: 0 0 auto;
  border-bottom: 1px solid var(--divider);
}
.detail-toolbar select {
  min-width: 132px;
  max-width: 220px;
}
.version-label {
  white-space: nowrap;
  font-size: 13px;
  color: var(--muted);
}
.numeric-cell {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.compact-count {
  color: var(--muted);
  font-size: 12px;
  white-space: nowrap;
}
.detail-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-left: 0;
}
.delete-action {
  color: var(--danger);
}
.upload-trigger {
  margin-left: 8px;
  white-space: nowrap;
}
.detail-tabs {
  display: flex;
  gap: 20px;
  margin-right: auto;
  align-self: stretch;
  flex-shrink: 0;
}
.detail-tabs button {
  padding: 16px 0;
  background: transparent;
  border-radius: 0;
  color: var(--muted);
  border-bottom: 2px solid transparent;
  font-size: 13px;
}
.detail-tabs button[aria-pressed='true'] {
  color: var(--primary);
  border-bottom-color: var(--primary);
  font-weight: 600;
}
.preview-note {
  margin: 0;
  padding: 12px 16px;
  color: var(--muted);
  font-size: 12px;
  flex: 0 0 auto;
  border-top: 1px solid var(--divider);
}
.quality-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.quality-summary > span {
  min-width: 0;
}
.quality-summary > .n-button {
  flex-shrink: 0;
}
.parse-failure {
  margin: 16px;
  padding: 16px;
  background: #fff4f2;
  border-radius: 6px;
  color: var(--danger);
}
.detail-notice {
  margin: 12px 16px;
}
.quality-table :is(th, td):nth-child(n + 3) {
  text-align: right;
}
.data-table td {
  min-width: 80px;
}
.data-table :is(th, td):first-child {
  min-width: 44px;
}
.upload-dialog {
  width: 460px;
  max-width: calc(100vw - 48px);
  max-height: calc(100dvh - 48px);
  overflow: auto;
  padding: 24px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-xl);
  color: inherit;
}
.upload-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}
.upload-form h2 {
  width: 100%;
  margin: 0 0 8px;
  font-size: 18px;
}
.upload-error {
  width: 100%;
  margin: 0;
}
.file-picker {
  position: relative;
  border: 1px dashed var(--border);
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 104px;
  background: var(--subtle);
  cursor: pointer;
}
.file-picker input {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
  width: 100%;
}
.file-picker:focus-within {
  outline: 2px solid var(--primary);
  outline-offset: 2px;
}
.upload-name {
  width: 100%;
  overflow-wrap: anywhere;
  color: var(--muted);
  font-size: 12px;
  margin-bottom: 12px;
}
.upload-form > .secondary {
  margin-left: auto;
}
.upload-form .notice {
  width: 100%;
  margin: 0;
}
</style>
