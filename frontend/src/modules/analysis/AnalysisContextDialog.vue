<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { NAlert, NButton, NCollapse, NCollapseItem, NInputNumber, NSelect } from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import { getVersion, listDatasets, listVersions, type Version } from '@/modules/datasets/api'
import { listSources, type Source } from '@/modules/sources/api'
import { listDocuments } from '@/modules/knowledge/api'

export interface AnalysisContext {
  dataset_id: string
  dataset_version_id?: string
  source_id?: string
  knowledge_version_ids: string[]
  related_inputs: { dataset_id: string; version_id: string }[]
  label: string
  budget_cents?: number
}
const props = defineProps<{ show: boolean; initial?: AnalysisContext | null }>()
const emit = defineEmits<{ 'update:show': [value: boolean]; confirm: [value: AnalysisContext] }>()
const mode = ref<'version' | 'source'>('version')
const sourceId = ref<string | null>(null)
const sources = ref<Source[]>([])
let sourceRequest = 0
async function loadSources() {
  const current = ++sourceRequest
  try {
    const result = await listSources()
    if (alive && current === sourceRequest) sources.value = result
  } catch (reason) {
    if (alive && current === sourceRequest)
      error.value = reason instanceof Error ? reason.message : '数据源加载失败'
  }
}
watch(mode, () => {
  versionRequest++
  relatedRequest++
  versions.value = []
  relatedVersions.value = {}
  primaryLoading.value = false
  relatedLoading.value = false
  datasetId.value = null
  versionId.value = null
  sourceId.value = null
  relatedIds.value = []
  if (mode.value === 'source') void loadSources()
  void searchDatasets()
})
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
const primaryLoading = ref(false)
const relatedLoading = ref(false)
let alive = true
let datasetRequest = 0
let knowledgeRequest = 0
let versionRequest = 0
let relatedRequest = 0
const ready = computed(
  () =>
    datasetId.value &&
    (mode.value === 'source'
      ? sourceId.value
      : !primaryLoading.value &&
        !relatedLoading.value &&
        versions.value.some((v) => v.id === versionId.value) &&
        relatedIds.value.every((id) =>
          (relatedVersions.value[id] || []).some((v) => v.id === relatedVersionIds.value[id]),
        )),
)
async function searchDatasets(q = '') {
  const serial = ++datasetRequest
  try {
    const result = await listDatasets({
      q,
      status: mode.value === 'version' ? 'ready' : '',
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
        if (
          version.trust_level !== 'unreviewed' &&
          version.is_active &&
          version.index_status === 'ready'
        )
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
    mode.value = props.initial?.source_id ? 'source' : 'version'
    await nextTick()
    if (!alive) return
    datasetId.value = null
    await nextTick()
    if (!alive) return
    sourceId.value = props.initial?.source_id || null
    datasetId.value = props.initial?.dataset_id || null
    knowledgeIds.value = [...(props.initial?.knowledge_version_ids || [])]
    relatedVersionIds.value = Object.fromEntries(
      (props.initial?.related_inputs || []).map((item) => [item.dataset_id, item.version_id]),
    )
    relatedIds.value = (props.initial?.related_inputs || []).map((item) => item.dataset_id)
    budget.value = props.initial?.budget_cents ? props.initial.budget_cents / 100 : null
    if (props.initial)
      datasets.value = [{ label: props.initial.label, value: props.initial.dataset_id }]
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
  primaryLoading.value = false
  if (!id || mode.value === 'source') return
  primaryLoading.value = true
  const preferred = props.initial?.dataset_id === id ? props.initial.dataset_version_id : null
  try {
    const result = await listVersions(id)
    const historical =
      preferred && !result.items.some((item) => item.id === preferred)
        ? await getVersion(id, preferred)
        : null
    if (alive && serial === versionRequest) {
      versions.value = [...result.items, ...(historical ? [historical] : [])].filter(
        (item) => item.status === 'ready',
      )
      versionId.value = preferred
        ? versions.value.find((item) => item.id === preferred)?.id || null
        : [...versions.value].sort((a, b) => b.version_no - a.version_no)[0]?.id || null
    }
  } catch (reason) {
    if (alive && serial === versionRequest)
      error.value = reason instanceof Error ? reason.message : '版本加载失败'
  } finally {
    if (alive && serial === versionRequest) primaryLoading.value = false
  }
})
watch(relatedIds, async (ids) => {
  const serial = ++relatedRequest
  relatedLoading.value = true
  relatedVersions.value = {}
  relatedVersionIds.value = Object.fromEntries(
    ids.map((id) => [id, relatedVersionIds.value[id] || null]),
  )
  try {
    const results = await Promise.all(
      ids.map(async (id) => {
        const result = await listVersions(id)
        const preferred = relatedVersionIds.value[id]
        if (preferred && !result.items.some((item) => item.id === preferred))
          result.items.push(await getVersion(id, preferred))
        return result
      }),
    )
    if (alive && serial === relatedRequest) {
      relatedVersions.value = Object.fromEntries(
        ids.map((id, index) => [
          id,
          results[index]!.items.filter((item) => item.status === 'ready'),
        ]),
      )
      for (const id of ids) {
        if (!relatedVersionIds.value[id])
          relatedVersionIds.value[id] =
            [...(relatedVersions.value[id] || [])].sort((a, b) => b.version_no - a.version_no)[0]
              ?.id || null
      }
    }
  } catch (reason) {
    if (alive && serial === relatedRequest)
      error.value = reason instanceof Error ? reason.message : '关联版本加载失败'
  } finally {
    if (alive && serial === relatedRequest) relatedLoading.value = false
  }
})
function confirm() {
  if (!ready.value) return
  emit('confirm', {
    dataset_id: datasetId.value!,
    ...(mode.value === 'source'
      ? { source_id: sourceId.value! }
      : { dataset_version_id: versionId.value! }),
    knowledge_version_ids: [...knowledgeIds.value],
    budget_cents: Math.round((budget.value || 0) * 100),
    related_inputs: (mode.value === 'source' ? [] : relatedIds.value).map((id) => ({
      dataset_id: id,
      version_id: relatedVersionIds.value[id]!,
    })),
    label:
      mode.value === 'source'
        ? `${sources.value.find((s) => s.id === sourceId.value)?.name || '只读数据源'} → ${datasets.value.find((d) => d.value === datasetId.value)?.label || '目标数据集'}`
        : `${datasets.value.find((item) => item.value === datasetId.value)?.label || '数据集'} · v${versions.value.find((item) => item.id === versionId.value)?.version_no || ''}${relatedIds.value.length ? '；关联：' + relatedIds.value.map((id) => `${datasets.value.find((d) => d.value === id)?.label || '数据集'} · v${relatedVersions.value[id]?.find((v) => v.id === relatedVersionIds.value[id])?.version_no || ''}`).join('、') : ''}`,
  })
  emit('update:show', false)
}
onBeforeUnmount(() => {
  alive = false
  sourceRequest++
  datasetRequest++
  knowledgeRequest++
  versionRequest++
  relatedRequest++
})
</script>
<template>
  <AppModal :show="show" title="选择数据" @update:show="emit('update:show', $event)">
    <form class="form-stack" @submit.prevent="confirm">
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <label
        >数据来源<NSelect
          v-model:value="mode"
          :options="[
            { label: '已上传的数据', value: 'version' },
            { label: '只读数据库', value: 'source' },
          ]" /></label
      ><label v-if="mode === 'source'"
        >只读连接<NSelect
          v-model:value="sourceId"
          :options="sources.map((s) => ({ label: s.name, value: s.id }))"
          placeholder="选择已配置数据源"
      /></label>
      <p v-if="mode === 'source'" class="muted">
        先由智能体生成查询，确认 SQL 后读取允许范围并保存快照，再确认分析计划。原数据库不修改。
      </p>
      <div :class="mode === 'version' ? 'form-columns' : undefined">
        <label
          >{{ mode === 'source' ? '快照目标数据集' : '数据集'
          }}<NSelect
            v-model:value="datasetId"
            filterable
            remote
            :loading="loading"
            :options="datasets"
            placeholder="选择数据集"
            @search="searchDatasets"
        /></label>
        <label v-if="mode === 'version'"
          >数据版本<NSelect
            v-model:value="versionId"
            filterable
            :disabled="!datasetId || primaryLoading"
            :loading="primaryLoading"
            :options="versions.map((item) => ({ label: `v${item.version_no}`, value: item.id }))"
            placeholder="选择已解析版本"
        /></label>
      </div>
      <details class="context-options">
        <summary>业务规则与费用限制（可选）</summary>
        <div class="form-stack">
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
          <label
            >本次对话费用上限（元，可选）<NInputNumber
              v-model:value="budget"
              :min="0"
              :max="1000"
              :precision="2"
              placeholder="使用系统默认限制"
          /></label>
          <p v-if="budget" class="muted">包含后续追问；需要系统已配置模型价格。</p>
        </div>
      </details>
      <NCollapse v-if="mode === 'version'"
        ><NCollapseItem
          :title="relatedIds.length ? `关联数据（已选${relatedIds.length}个）` : '关联数据（可选）'"
          name="related"
        >
          <div class="form-stack">
            <p class="muted">
              销售对比可关联维度表或退款表，还需在分析计划中确认关联键与用途。通用统计、异常和预测仅使用主表，请勿添加关联资料。
            </p>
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
                :loading="relatedLoading"
                :disabled="relatedLoading"
                :options="
                  (relatedVersions[id] || []).map((item) => ({
                    label: `v${item.version_no}`,
                    value: item.id,
                  }))
                "
            /></label>
          </div> </NCollapseItem
      ></NCollapse>
    </form>
    <template #footer
      ><NButton @click="emit('update:show', false)">取消</NButton
      ><NButton type="primary" :disabled="!ready" @click="confirm">使用所选资料</NButton></template
    >
  </AppModal>
</template>
<style scoped>
.context-options summary {
  cursor: pointer;
  color: var(--ink-3);
  margin-bottom: 12px;
}
</style>
