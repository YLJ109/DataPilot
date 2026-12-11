<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { NAlert, NButton, NModal } from 'naive-ui'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import SourceDialog from './SourceDialog.vue'
import SourceDataDrawer from './SourceDataDrawer.vue'
import { deleteSource, listSources, testSource, type Source } from './api'
const sources = ref<Source[]>([])
const error = ref('')
const notice = ref('')
const loading = ref(false)
const showForm = ref(false)
const editing = ref<Source>()
const inspecting = ref<Source | null>(null)
const deleting = ref<Source | null>(null)
const busy = ref(false)
const testing = ref<string | null>(null)
let alive = true
let controller: AbortController | undefined
async function load() {
  controller?.abort()
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = ''
  try {
    const data = await listSources(request.signal)
    if (alive && !request.signal.aborted) sources.value = data
  } catch (reason) {
    if (alive && !request.signal.aborted)
      error.value = reason instanceof Error ? reason.message : '数据源读取失败'
  } finally {
    if (alive && !request.signal.aborted) loading.value = false
  }
}
function edit(source?: Source) {
  editing.value = source
  showForm.value = true
}
async function saved() {
  showForm.value = false
  await load()
}
async function test(source: Source) {
  if (testing.value) return
  testing.value = source.id
  notice.value = ''
  error.value = ''
  try {
    const result = await testSource(source.id)
    if (alive)
      notice.value =
        result.connected && result.read_only
          ? `${source.name}：连接成功，已确认只读访问。`
          : '连接状态未能确认，请核对配置。'
  } catch (reason) {
    if (alive) error.value = reason instanceof Error ? reason.message : '连接测试失败'
  } finally {
    if (alive) testing.value = null
  }
}
async function remove() {
  if (!deleting.value || busy.value) return false
  busy.value = true
  error.value = ''
  try {
    await deleteSource(deleting.value.id)
    if (alive) {
      deleting.value = null
      await load()
    }
  } catch (reason) {
    if (alive) error.value = reason instanceof Error ? reason.message : '删除连接失败'
  } finally {
    if (alive) busy.value = false
  }
  return false
}
void load()
onBeforeUnmount(() => {
  alive = false
  controller?.abort()
})
</script>
<template>
  <WorkspaceLayout section="数据源" section-icon="plug" section-path="/sources"
    ><template #actions><NButton type="primary" @click="edit()">新增数据源</NButton></template>
    <div class="workspace-page">
      <div class="page-toolbar">
        <span class="muted">{{ sources.length }} 个 PostgreSQL 连接</span
        ><span class="grow" /><NButton :loading="loading" @click="load">刷新</NButton>
      </div>
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert
      ><NAlert v-if="notice" type="success" closable @close="notice = ''">{{ notice }}</NAlert>
      <p v-if="loading" role="status">正在读取连接…</p>
      <div v-else-if="sources.length" class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>连接</th>
              <th>数据库 / 主机</th>
              <th>读取范围</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="source in sources" :key="source.id">
              <td>
                <strong>{{ source.name }}</strong
                ><small>{{ source.username }}</small>
              </td>
              <td>
                {{ source.database }}<small>{{ source.host }}:{{ source.port }}</small>
              </td>
              <td>{{ source.allowed_tables.length }} 张允许表</td>
              <td>
                <NButton
                  text
                  type="primary"
                  :loading="testing === source.id"
                  :disabled="!!testing"
                  @click="test(source)"
                  >测试连接</NButton
                ><NButton text type="primary" @click="inspecting = source">查看数据</NButton
                ><NButton text @click="edit(source)">编辑</NButton
                ><NButton text type="error" @click="deleting = source">删除</NButton>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!error" class="empty-state">
        尚未配置数据源。新增只读 PostgreSQL 连接后，可预览允许表并导入数据快照。
      </p>
    </div>
    <SourceDialog
      v-if="showForm"
      :source="editing"
      @close="showForm = false"
      @saved="saved"
    /><SourceDataDrawer v-if="inspecting" :source="inspecting" @close="inspecting = null" />
    <NModal
      :show="!!deleting"
      preset="dialog"
      title="删除数据源连接？"
      positive-text="删除连接"
      negative-text="取消"
      :loading="busy"
      @negative-click="deleting = null"
      @close="deleting = null"
      @positive-click="remove"
      >仅删除此连接配置，不删除已导入的数据版本。<NAlert v-if="error" type="error">{{
        error
      }}</NAlert></NModal
    >
  </WorkspaceLayout>
</template>
<style scoped>
.data-table small {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  font-weight: 400;
  color: var(--ink-3);
}
.data-table {
  min-width: 760px;
}
.data-table td:first-child,
.data-table td:nth-child(2) {
  max-width: 260px;
  overflow-wrap: anywhere;
}
</style>
