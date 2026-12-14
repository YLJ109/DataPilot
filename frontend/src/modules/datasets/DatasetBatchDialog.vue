<script setup lang="ts">
import { computed, ref } from 'vue'
import { NAlert, NButton, NInput } from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import { useBatchImport } from './useBatchImport'
defineProps<{ show: boolean }>()
const emit = defineEmits<{ 'update:show': [value: boolean]; changed: [] }>()
const { items, busy, error, choose, start, reset } = useBatchImport(() => emit('changed'))
const statuses = {
  waiting: '等待导入',
  creating: '创建数据集',
  uploading: '上传中',
  uploaded: '已上传，等待解析',
  failed: '导入失败，可重试',
  uncertain: '结果待核对',
  invalid: '文件不可用',
}
const fileInput = ref<HTMLInputElement>()
const canStart = computed(() => items.value.some((i) => ['waiting', 'failed'].includes(i.status)))
function selectFiles(event: Event) {
  choose(Array.from((event.target as HTMLInputElement).files || []))
  ;(event.target as HTMLInputElement).value = ''
}
</script>
<template>
  <AppModal
    :show="show"
    title="批量导入数据"
    :width="1000"
    :busy="busy"
    @update:show="(value) => emit('update:show', value)"
    ><div class="form-stack">
      <p class="muted">
        每个文件创建独立数据集和版本，不自动拼接。上传并解析完成后可在对话选择主表；销售对比还可配置维度表或退款关联。通用统计、异常和预测仅使用主表。
      </p>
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
                  >{{ statuses[item.status]
                  }}{{
                    item.status === 'uploading' && item.progress !== null
                      ? ` ${item.progress}%`
                      : ''
                  }}</span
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
      ><NButton v-if="items.length" :disabled="busy" @click="reset">清空列表</NButton
      ><NButton type="primary" :loading="busy" :disabled="!canStart" @click="start"
        >导入待处理文件</NButton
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
