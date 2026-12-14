<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { NAlert, NButton, NPagination, NSelect } from 'naive-ui'
import SearchField from '@/shared/ui/SearchField.vue'
import TaskRunDetails from './TaskRunDetails.vue'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import { getTask, listTasks, statusLabel, type Task } from '@/modules/analysis/api'

const route = useRoute()
const returnTarget = computed(() => {
  const source = route.query.source
  const sourceId = route.query.sourceId
  if (
    typeof sourceId === 'string' &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(sourceId)
  ) {
    if (source === 'workflow')
      return { to: { path: '/workflows', query: { workflow: sourceId } }, label: '返回工作流历史' }
    if (source === 'evaluation') return { to: `/evaluations/${sourceId}`, label: '返回评测结果' }
    if (source === 'report') return { to: `/reports/${sourceId}`, label: '返回报告' }
    if (source === 'analysis') return { to: `/analysis/${sourceId}`, label: '返回对话' }
  }
  return { to: `/analysis/${route.params.id}`, label: '返回对话' }
})
const tasks = ref<Task[]>([])
const task = ref<Task | null>(null)
const page = ref(1)
const total = ref(0)
const search = ref('')
const query = ref('')
const status = ref<string | null>(null)
function applySearch() {
  const samePage = page.value === 1
  page.value = 1
  query.value = search.value
  if (samePage) void load()
}
const error = ref('')
const loading = ref(false)
let serial = 0
async function load() {
  const current = ++serial
  loading.value = true
  error.value = ''
  task.value = null
  try {
    if (route.params.id) {
      const result = await getTask(String(route.params.id))
      if (current === serial) task.value = result
    } else {
      const result = await listTasks(page.value, undefined, query.value, status.value || '')
      if (current === serial) {
        tasks.value = result.items
        total.value = result.total
      }
    }
  } catch (reason) {
    if (current === serial)
      error.value = reason instanceof Error ? reason.message : '运行记录加载失败'
  } finally {
    if (current === serial) loading.value = false
  }
}
watch([() => route.params.id, page], load, { immediate: true })
onBeforeUnmount(() => {
  serial++
})
</script>
<template>
  <WorkspaceLayout section="运行记录" section-icon="activity" section-path="/runs">
    <template v-if="!route.params.id" #search
      ><form @submit.prevent="applySearch">
        <SearchField
          v-model="search"
          label="搜索运行记录"
          placeholder="搜索问题"
          @search="applySearch"
        /></form
    ></template>
    <div class="workspace-page">
      <div class="page-toolbar">
        <form v-if="!route.params.id" class="toolbar-filters" @submit.prevent="applySearch">
          <NSelect
            v-model:value="status"
            clearable
            style="width: 150px"
            placeholder="全部状态"
            :options="Object.entries(statusLabel).map(([value, label]) => ({ value, label }))"
            @update:value="applySearch"
          />
        </form>
        <RouterLink v-if="route.params.id" to="/runs">← 运行记录</RouterLink
        ><span class="grow" /><NButton :loading="loading" @click="load">刷新</NButton>
      </div>
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
      <p v-if="loading" role="status">正在加载…</p>
      <template v-else-if="!route.params.id"
        ><table v-if="tasks.length" class="data-table">
          <thead>
            <tr>
              <th>问题</th>
              <th>状态</th>
              <th>创建时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in tasks" :key="item.id">
              <td>{{ item.question }}</td>
              <td>{{ statusLabel[item.status] }}</td>
              <td>{{ new Date(item.created_at).toLocaleString() }}</td>
              <td><RouterLink :to="`/runs/${item.id}`">查看运行</RouterLink></td>
            </tr>
          </tbody>
        </table>
        <p v-else-if="!error" class="empty-state">
          {{
            query || status
              ? '没有符合筛选条件的运行记录，可清空搜索或状态重试。'
              : '尚未发起分析。前往智能体对话，选择资料并发送问题后，运行记录会显示在这里。'
          }}
        </p>
        <NPagination v-if="total > 20" v-model:page="page" :item-count="total" :page-size="20"
      /></template>
      <template v-else-if="task"
        ><div class="page-toolbar">
          <span>{{ task.question }}</span
          ><span class="grow" /><RouterLink :to="returnTarget.to">{{
            returnTarget.label
          }}</RouterLink>
        </div>
        <div class="content-panel"><TaskRunDetails :task="task" /></div>
      </template></div
  ></WorkspaceLayout>
</template>
