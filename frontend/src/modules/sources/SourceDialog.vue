<script setup lang="ts">
import { onBeforeUnmount, reactive, ref } from 'vue'
import { NAlert, NButton, NInput, NInputNumber, NSelect } from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import { saveSource, type Source, type SourceInput } from './api'
const props = defineProps<{ source?: Source }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const form = reactive<SourceInput>({
  name: props.source?.name || '',
  host: props.source?.host || '',
  port: props.source?.port || 5432,
  database: props.source?.database || '',
  username: props.source?.username || '',
  password: '',
  ssl_mode: props.source?.ssl_mode || 'require',
  allowed_tables: props.source?.allowed_tables.map((table) => ({ ...table })) || [
    { schema_name: 'public', table_name: '' },
  ],
})
const busy = ref(false)
const error = ref('')
let alive = true
async function save() {
  if (busy.value) return
  error.value = ''
  if (
    ![form.name, form.host, form.database, form.username].every((value) => value.trim()) ||
    (!props.source && !form.password) ||
    !form.allowed_tables.every((table) => table.schema_name.trim() && table.table_name.trim())
  ) {
    error.value = '请填写连接信息、口令和至少一张允许的表'
    return
  }
  busy.value = true
  try {
    await saveSource({ ...form, password: form.password || undefined }, props.source?.id)
    if (alive) {
      form.password = ''
      emit('saved')
    }
  } catch (reason) {
    if (alive) error.value = reason instanceof Error ? reason.message : '连接保存失败'
  } finally {
    if (alive) busy.value = false
  }
}
onBeforeUnmount(() => {
  alive = false
  form.password = ''
})
</script>
<template>
  <AppModal
    :show="true"
    :title="source ? '编辑数据源' : '新增数据源'"
    :width="720"
    :busy="busy"
    @update:show="emit('close')"
  >
    <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
    <form class="form-stack" @submit.prevent="save">
      <label
        >连接名称<NInput
          v-model:value="form.name"
          maxlength="120"
          :disabled="busy"
          :input-props="{ 'aria-label': '连接名称' }"
      /></label>
      <div class="form-columns">
        <label
          >PostgreSQL 主机<NInput
            v-model:value="form.host"
            :disabled="busy"
            placeholder="主机名或 IP"
            :input-props="{ 'aria-label': 'PostgreSQL主机' }" /></label
        ><label
          >端口<NInputNumber
            v-model:value="form.port"
            :disabled="busy"
            :min="1"
            :max="65535"
            :show-button="false"
        /></label>
      </div>
      <div class="form-columns">
        <label
          >数据库<NInput
            v-model:value="form.database"
            :disabled="busy"
            :input-props="{ 'aria-label': '数据库名称' }" /></label
        ><label
          >只读用户名<NInput
            v-model:value="form.username"
            :disabled="busy"
            :input-props="{ 'aria-label': '只读用户名' }"
        /></label>
      </div>
      <label
        >{{ source ? '更新口令（留空保留现有口令）' : '连接口令'
        }}<NInput
          v-model:value="form.password"
          type="password"
          :disabled="busy"
          show-password-on="click"
          :input-props="{ autocomplete: 'new-password', 'aria-label': '连接口令' }"
      /></label>
      <label
        >TLS 模式<NSelect
          v-model:value="form.ssl_mode"
          :disabled="busy"
          :options="[
            { label: '要求加密', value: 'require' },
            { label: '加密并验证主机证书', value: 'verify-full' },
            { label: '不使用 TLS（仅可信本地环境）', value: 'disable' },
          ]"
      /></label>
      <div class="source-table-heading">
        <strong>允许读取的表</strong
        ><NButton
          size="small"
          :disabled="busy || form.allowed_tables.length >= 100"
          @click="form.allowed_tables.push({ schema_name: 'public', table_name: '' })"
          >添加表</NButton
        >
      </div>
      <div v-for="(table, index) in form.allowed_tables" :key="index" class="allowed-table-row">
        <NInput
          v-model:value="table.schema_name"
          :disabled="busy"
          placeholder="Schema"
          :input-props="{ 'aria-label': `表${index + 1}Schema` }"
        /><NInput
          v-model:value="table.table_name"
          :disabled="busy"
          placeholder="表名"
          :input-props="{ 'aria-label': `表${index + 1}名称` }"
        /><NButton
          text
          :disabled="busy || form.allowed_tables.length === 1"
          @click="form.allowed_tables.splice(index, 1)"
          >移除</NButton
        >
      </div>
      <p class="muted source-hint">
        仅访问显式允许且账户有权限读取的表。口令不回显；导入创建数据快照，不修改源数据库。
      </p>
    </form>
    <template #footer
      ><NButton :disabled="busy" @click="emit('close')">取消</NButton
      ><NButton type="primary" :loading="busy" @click="save">保存连接</NButton></template
    >
  </AppModal>
</template>
<style scoped>
.source-table-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.allowed-table-row {
  display: grid;
  grid-template-columns: 1fr 1fr auto;
  align-items: center;
  gap: 8px;
}
.source-hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.7;
}
</style>
