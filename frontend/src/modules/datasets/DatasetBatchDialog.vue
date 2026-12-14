<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NAlert, NButton, NInput } from 'naive-ui'
import { RouterLink } from 'vue-router'
import AppModal from '@/shared/ui/AppModal.vue'
import { useBatchImport } from './useBatchImport'
const props = defineProps<{ show: boolean }>()
const emit = defineEmits<{ 'update:show': [value: boolean]; changed: [] }>()
const { items, busy, checking, error, choose, start, reset, refreshVersions } = useBatchImport(() =>
  emit('changed'),
)
const statuses = {
  waiting: '等待上传',
  creating: '准备上传',
  uploading: '上传中',
  uploaded: '已上传，等待解析',
  failed: '上传失败，可重试',
  uncertain: '结果待核对',
  invalid: '文件不可用',
}
const fileInput = ref<HTMLInputElement>()
const canStart = computed(() => items.value.some((i) => ['waiting', 'failed'].includes(i.status)))
let refreshTimer: ReturnType<typeof setInterval> | undefined
function stopRefresh() {
  if (refreshTimer) clearInterval(refreshTimer)
  refreshTimer = undefined
}
watch(
  [
    () => props.show,
    () =>
      items.value.some(
        (item) =>
          item.status === 'uploaded' && !['ready', 'failed'].includes(item.versionStatus || ''),
      ),
  ],
  ([show, pending]) => {
    stopRefresh()
    if (show && pending)
      refreshTimer = setInterval(() => {
        if (!busy.value && !checking.value) void refreshVersions()
      }, 3000)
  },
)
onBeforeUnmount(stopRefresh)
function hasUnfinished() {
  return busy.value || checking.value || items.value.some((item) => item.status !== 'uploaded')
}
function acceptFiles(files: File[]) {
  if (hasUnfinished()) {
    emit('update:show', true)
    return
  }
  reset()
  choose(files)
  emit('update:show', true)
}
defineExpose({ hasUnfinished, acceptFiles })
function selectFiles(event: Event) {
  choose(Array.from((event.target as HTMLInputElement).files || []))
  ;(event.target as HTMLInputElement).value = ''
}
</script>
<template>
  <AppModal
    :show="show"
    title="上传数据"
    :width="1000"
    :busy="busy"
    @update:show="(value) => emit('update:show', value)"
    ><div class="form-stack">
      <p class="muted">每个文件保存为一份数据，名称可以修改。解析完成后即可提问。</p>
      <div class="batch-file">
        <NButton :disabled="busy || items.length > 0" @click="fileInput?.click()"
          >选择 CSV / XLSX 文件（最多10个）</NButton
        ><input
          ref="fileInput"
          type="file"
          hidden
          multiple
          accept=".csv,.xlsx"
          :disabled="busy || items.length > 0"
          aria-label="批量选择数据文件"
          @change="selectFiles"
        />
      </div>
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <div v-if="items.length" class="batch-scroll">
        <table class="data-table" aria-label="批量导入文件">
          <thead>
            <tr>
              <th>文件</th>
              <th>数据集名称</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td>{{ item.file.name }}</td>
              <td>
                <NInput
                  v-model:value="item.name"
                  :disabled="
                    busy ||
                    !!item.datasetId ||
                    item.status === 'uncertain' ||
                    item.status === 'invalid'
                  "
                  :maxlength="120"
                  :input-props="{ 'aria-label': `${item.file.name}的数据集名称` }"
                />
              </td>
              <td>
                <span
                  >{{
                    item.status === 'uploaded' && item.versionStatus === 'ready'
                      ? '解析完成'
                      : item.status === 'uploaded' && item.versionStatus === 'failed'
                        ? '解析失败'
                        : item.status === 'uploaded' && item.versionStatus === 'processing'
                          ? '解析中'
                          : statuses[item.status]
                  }}{{
                    item.status === 'uploading' && item.progress !== null
                      ? ` ${item.progress}%`
                      : ''
                  }}</span
                >
                <RouterLink
                  v-if="item.versionStatus === 'ready' && item.datasetId && item.versionId"
                  :to="{
                    path: '/analysis',
                    query: { dataset: item.datasetId, version: item.versionId, name: item.name },
                  }"
                  >用这份数据提问</RouterLink
                >
                <p v-if="item.error" class="batch-error" role="status">{{ item.error }}</p>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <template #footer
      ><NButton :disabled="busy" @click="emit('update:show', false)">关闭</NButton
      ><NButton
        v-if="items.some((item) => item.status === 'uploaded')"
        :loading="checking"
        :disabled="busy"
        @click="refreshVersions"
        >刷新解析状态</NButton
      ><NButton v-if="items.length" :disabled="busy || checking" @click="reset">清空列表</NButton
      ><NButton type="primary" :loading="busy" :disabled="!canStart" @click="start"
        >开始上传</NButton
      ></template
    ></AppModal
  >
</template>
<style scoped>
.batch-file {
  display: grid;
  gap: 8px;
}
.batch-scroll {
  overflow: auto;
}
.batch-error {
  max-width: 280px;
  color: var(--danger-text);
  margin: 6px 0 0;
  font-size: 12px;
}
.batch-scroll td:first-child {
  max-width: 240px;
  overflow-wrap: anywhere;
}
.batch-scroll td:nth-child(2) {
  min-width: 220px;
}
</style>
