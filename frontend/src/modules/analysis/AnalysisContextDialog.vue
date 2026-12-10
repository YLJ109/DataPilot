<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NAlert, NButton, NCollapse, NCollapseItem, NInputNumber, NSelect } from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import { listDatasets, listVersions, type Version } from '@/modules/datasets/api'
import { listDocuments } from '@/modules/knowledge/api'

export interface AnalysisContext {
  dataset_id: string
  dataset_version_id: string
  knowledge_version_ids: string[]
  related_inputs: { dataset_id: string; version_id: string }[]
  label: string
  budget_cents?: number
}
const props = defineProps<{ show: boolean }>()
const emit = defineEmits<{ 'update:show': [value: boolean]; confirm: [value: AnalysisContext] }>()
const datasetId = ref<string | null>(null)
const versionId = ref<string | null>(null)
const knowledgeIds = ref<string[]>([])
const relatedIds = ref<string[]>([])
const relatedVersionIds = ref<Record<string, string | null>>({})
const relatedVersions = ref<Record<string, Version[]>>({})
const datasets = ref<{ label: string; value: string }[]>([])
const knowledge = ref<{ label: string; value: string }[]>([])
const versions = ref<Version[]>([])
const error = ref('')
const budget = ref<number | null>(null)
const loading = ref(false)
let alive = true
let datasetRequest = 0
let knowledgeRequest = 0
let versionRequest = 0
let relatedRequest = 0
const ready = computed(
  () =>
    datasetId.value &&
    versionId.value &&
    relatedIds.value.every((id) => relatedVersionIds.value[id]),
)
async function searchDatasets(q = '') {
  const serial = ++datasetRequest
  try {
    const result = await listDatasets({
      q,
      status: 'ready',
      sort: 'recent',
      page: 1,
      page_size: 50,
    })
    if (!alive || serial !== datasetRequest) return
    const selected = new Set([datasetId.value, ...relatedIds.value])
    const options = new Map(
      datasets.value.filter((item) => selected.has(item.value)).map((item) => [item.value, item]),
    )
    for (const item of result.items) options.set(item.id, { label: item.name, value: item.id })
    datasets.value = [...options.values()]
  } catch (reason) {
    if (alive && serial === datasetRequest)
      error.value = reason instanceof Error ? reason.message : '数据集加载失败'
  }
}
async function searchKnowledge(q = '') {
  const serial = ++knowledgeRequest
  try {
    const result = await listDocuments(1, undefined, q)
    if (!alive || serial !== knowledgeRequest) return
    const options = new Map(
      knowledge.value
        .filter((item) => knowledgeIds.value.includes(item.value))
        .map((item) => [item.value, item]),
    )
    for (const document of result.items)
      for (const version of document.versions)
        if (version.trust_level !== 'unreviewed' && version.is_active)
          options.set(version.id, {
            label: `${document.title} · v${version.version_no}`,
            value: version.id,
          })
    knowledge.value = [...options.values()]
  } catch (reason) {
    if (alive && serial === knowledgeRequest)
      error.value = reason instanceof Error ? reason.message : '知识加载失败'
  }
}
watch(
  () => props.show,
  async (show) => {
    if (!show) return
    error.value = ''
    loading.value = true
    await Promise.all([searchDatasets(), searchKnowledge()])
    if (alive) loading.value = false
  },
  { immediate: true },
)
watch(datasetId, async (id) => {
  const serial = ++versionRequest
  versionId.value = null
  versions.value = []
  relatedIds.value = relatedIds.value.filter((value) => value !== id)
  if (!id) return
  try {
    const result = await listVersions(id)
    if (alive && serial === versionRequest)
      versions.value = result.items.filter((item) => item.status === 'ready')
  } catch (reason) {
    if (alive && serial === versionRequest)
      error.value = reason instanceof Error ? reason.message : '版本加载失败'
  }
})
watch(relatedIds, async (ids) => {
  const serial = ++relatedRequest
  relatedVersionIds.value = Object.fromEntries(
    ids.map((id) => [id, relatedVersionIds.value[id] || null]),
  )
  try {
    const results = await Promise.all(ids.map((id) => listVersions(id)))
    if (alive && serial === relatedRequest)
      relatedVersions.value = Object.fromEntries(
        ids.map((id, index) => [
          id,
          results[index]!.items.filter((item) => item.status === 'ready'),
        ]),
      )
  } catch (reason) {
    if (alive && serial === relatedRequest)
      error.value = reason instanceof Error ? reason.message : '关联版本加载失败'
  }
})
function confirm() {
  if (!ready.value) return
  emit('confirm', {
    dataset_id: datasetId.value!,
    dataset_version_id: versionId.value!,
    knowledge_version_ids: [...knowledgeIds.value],
    budget_cents: Math.round((budget.value || 0) * 100),
    related_inputs: relatedIds.value.map((id) => ({
      dataset_id: id,
      version_id: relatedVersionIds.value[id]!,
    })),
    label: `${datasets.value.find((item) => item.value === datasetId.value)?.label || '数据集'} · v${versions.value.find((item) => item.id === versionId.value)?.version_no || ''}`,
  })
  emit('update:show', false)
}
onBeforeUnmount(() => {
  alive = false
  datasetRequest++
  knowledgeRequest++
  versionRequest++
  relatedRequest++
})
</script>
<template>
  <AppModal :show="show" title="选择分析资料" @update:show="emit('update:show', $event)">
    <form class="form-stack" @submit.prevent="confirm">
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <div class="form-columns">
        <label
          >数据集<NSelect
            v-model:value="datasetId"
            filterable
            remote
            :loading="loading"
            :options="datasets"
            placeholder="选择数据集"
            @search="searchDatasets"
        /></label>
        <label
          >数据版本<NSelect
            v-model:value="versionId"
            filterable
            :disabled="!datasetId"
            :options="versions.map((item) => ({ label: `v${item.version_no}`, value: item.id }))"
            placeholder="选择已解析版本"
        /></label>
      </div>
      <label
        >业务口径<NSelect
          v-model:value="knowledgeIds"
          multiple
          filterable
          remote
          clearable
          :options="knowledge"
          placeholder="选择已审核并索引的知识版本"
          @search="searchKnowledge"
      /></label>
      <NCollapse
        ><NCollapseItem title="关联数据（可选）" name="related">
          <div class="form-stack">
            <label
              >关联数据集（最多3个）<NSelect
                v-model:value="relatedIds"
                multiple
                filterable
                remote
                :max="3"
                :options="datasets.filter((item) => item.value !== datasetId)"
                placeholder="退款表、产品表等"
                @search="searchDatasets"
            /></label>
            <label v-for="id in relatedIds" :key="id"
              >{{ datasets.find((item) => item.value === id)?.label }} · 数据版本<NSelect
                v-model:value="relatedVersionIds[id]"
                :options="
                  (relatedVersions[id] || []).map((item) => ({
                    label: `v${item.version_no}`,
                    value: item.id,
                  }))
                "
            /></label>
          </div> </NCollapseItem
      ></NCollapse>
      <label
        >本次对话费用上限（元，可选）
        <NInputNumber
          v-model:value="budget"
          :min="0"
          :max="1000"
          :precision="2"
          placeholder="留空使用调用次数上限"
        />
      </label>
      <p v-if="budget" class="muted">包含本次对话的后续追问；服务端未配置模型价格时无法启用。</p>
    </form>
    <template #footer
      ><NButton @click="emit('update:show', false)">取消</NButton
      ><NButton type="primary" :disabled="!ready" @click="confirm">使用所选资料</NButton></template
    >
  </AppModal>
</template>
