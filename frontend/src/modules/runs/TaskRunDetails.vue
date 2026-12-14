<script setup lang="ts">
import { taskFailure, safeFailureMessage } from '@/modules/analysis/taskFailure'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NAlert, NButton, NTabPane, NTabs, NTag } from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import {
  getEvents,
  eventLabel,
  phaseLabel,
  statusLabel,
  stepLabel,
  type Step,
  type Task,
  type TaskEvent,
} from '@/modules/analysis/api'
const props = defineProps<{ task: Task }>()
const failure = computed(() => taskFailure(props.task))
const selectedStep = ref<Step | null>(null)
const tab = ref('steps')
const events = ref<TaskEvent[]>([])
const error = ref('')
const loading = ref(false)
const more = ref(true)
let generation = 0
watch(
  () => props.task.id,
  () => {
    generation++
    loading.value = false
    events.value = []
    more.value = true
    selectedStep.value = null
    tab.value = 'steps'
  },
)
onBeforeUnmount(() => {
  generation++
})
async function loadEvents() {
  if (loading.value) return
  const current = generation
  loading.value = true
  error.value = ''
  try {
    const rows = await getEvents(props.task.id, events.value.at(-1)?.id || 0)
    if (current === generation) {
      const known = new Set(events.value.map((item) => item.id))
      events.value.push(...rows.filter((item) => !known.has(item.id)))
      more.value = rows.length === 200
    }
  } catch (reason) {
    if (current === generation)
      error.value = reason instanceof Error ? reason.message : '事件加载失败'
  } finally {
    if (current === generation) loading.value = false
  }
}
watch(tab, (value) => {
  if (value === 'events' && !events.value.length) void loadEvents()
})
</script>
<template>
  <div class="run-detail">
    <div class="resource-summary">
      <NTag>{{ statusLabel[task.status] }}</NTag
      ><span>{{ phaseLabel[task.phase] || task.phase }}</span>
    </div>
    <NAlert v-if="failure" type="error"
      ><p>{{ failure.summary }}</p>
      <p>{{ failure.guidance }}</p>
      <details v-if="failure.code">
        <summary>错误标识</summary>
        {{ failure.code }}
      </details></NAlert
    >
    <dl v-if="task.usage" class="info-grid">
      <div>
        <dt>模型调用</dt>
        <dd>{{ task.usage.model_calls }} 次</dd>
      </div>
      <div v-if="task.budget_cents">
        <dt>对话费用上限</dt>
        <dd>¥{{ (task.budget_cents / 100).toFixed(2) }}</dd>
      </div>
      <div>
        <dt>费用</dt>
        <dd v-if="task.usage.cost_cents != null">
          ¥{{ (task.usage.cost_cents / 100).toFixed(2) }}（配置价格核算）
        </dd>
        <dd v-else>未知 · {{ task.usage.complete ? '价格或账单未完整确认' : '部分用量缺失' }}</dd>
        <dd v-if="task.usage.reserved_cost_cents">
          含预留 ¥{{ (task.usage.reserved_cost_cents / 100).toFixed(2) }}
        </dd>
      </div>
    </dl>
    <details class="run-diagnostics">
      <summary>技术详情</summary>
      <dl class="info-grid">
        <div>
          <dt>计划版本</dt>
          <dd>{{ task.plan_revision }}</dd>
        </div>
        <div v-if="task.usage">
          <dt>输入 / 输出用量</dt>
          <dd>{{ task.usage.input_tokens }} / {{ task.usage.output_tokens }} token</dd>
        </div>
      </dl>
    </details>
    <NTabs v-model:value="tab" type="line" animated>
      <NTabPane name="steps" tab="执行步骤">
        <div v-if="task.steps?.length" class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>步骤</th>
                <th>尝试</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="step in task.steps" :key="step.id">
                <td>{{ stepLabel[step.kind] || step.kind }}</td>
                <td>{{ step.attempt_no }}</td>
                <td>{{ statusLabel[step.status] || step.status }}</td>
                <td>
                  <NButton text type="primary" @click="selectedStep = step">查看结果</NButton>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="!task.steps?.length" class="empty-state">任务尚未开始执行</p>
      </NTabPane>
      <NTabPane name="events" tab="任务事件">
        <NAlert v-if="error" type="error">{{ error }}</NAlert>
        <div v-if="events.length" class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>序号</th>
                <th>事件</th>
                <th>时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="event in events" :key="event.id">
                <td>{{ event.id }}</td>
                <td>{{ eventLabel[event.type] || event.type }}</td>
                <td>{{ new Date(event.created_at).toLocaleString() }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="list-footer">
          <NButton v-if="more || error" :loading="loading" @click="loadEvents">{{
            error ? '重试' : '加载事件'
          }}</NButton>
        </div>
      </NTabPane>
    </NTabs>
    <AppModal
      :show="!!selectedStep"
      :title="`${stepLabel[selectedStep?.kind || ''] || '步骤'}结果`"
      :width="760"
      @update:show="selectedStep = null"
    >
      <NAlert v-if="selectedStep?.error_message" type="error">{{
        safeFailureMessage(selectedStep.error_message) || '该步骤未完成，详细错误信息未公开。'
      }}</NAlert>
      <pre v-if="selectedStep?.output_payload != null" class="payload-view">{{
        JSON.stringify(selectedStep.output_payload, null, 2)
      }}</pre>
      <p v-else class="empty-state">
        {{
          selectedStep?.status === 'running'
            ? '步骤执行中，完成后显示结果。'
            : selectedStep?.status === 'failed'
              ? '该步骤失败，未生成结果。'
              : '该步骤尚未生成结果。'
        }}
      </p>
    </AppModal>
  </div>
</template>

<style scoped>
.run-diagnostics {
  margin: 12px 0;
}
.run-diagnostics summary {
  cursor: pointer;
  color: var(--ink-3);
}
</style>
