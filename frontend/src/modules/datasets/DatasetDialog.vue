<script setup lang="ts">
import { ref } from 'vue'
import { NAlert, NButton, NInput, NModal } from 'naive-ui'

const props = defineProps<{
  mode: 'create' | 'rename' | 'delete'
  name: string
  busy: boolean
  error: string
}>()
const emit = defineEmits<{ close: []; confirm: [name: string] }>()

const name = ref(props.mode === 'rename' ? props.name : '')
const show = ref(true)
const titles = { create: '新建数据集', rename: '重命名数据集', delete: '删除数据集' }

function close() {
  if (!props.busy) emit('close')
}

function submit() {
  if (props.busy || !name.value.trim()) return
  if (props.mode === 'delete' && name.value !== props.name) return
  emit('confirm', name.value.trim())
}
</script>

<template>
  <NModal :show="show" :mask-closable="!busy" :close-on-esc="!busy" @update:show="close">
    <div
      class="dataset-dialog"
      role="dialog"
      aria-modal="true"
      aria-labelledby="dataset-dialog-title"
    >
      <h2 id="dataset-dialog-title">{{ titles[mode] }}</h2>
      <p v-if="mode === 'delete'" class="dialog-lead">
        将永久删除「{{ props.name }}」及其全部版本和原文件。请输入数据集名称确认。
      </p>

      <fieldset :disabled="busy">
        <label for="dataset-name">{{ mode === 'delete' ? '确认名称' : '数据集名称' }}</label>
        <NInput
          v-model:value="name"
          size="large"
          :input-props="{ id: 'dataset-name', maxlength: 120, autocomplete: 'off' }"
          @keyup.enter="submit"
        />
        <NAlert v-if="error" type="error" class="dialog-error">{{ error }}</NAlert>

        <div class="dialog-actions">
          <NButton secondary :disabled="busy" @click="close">取消</NButton>
          <NButton
            :type="mode === 'delete' ? 'error' : 'primary'"
            :loading="busy"
            :disabled="!name.trim() || (mode === 'delete' && name !== props.name)"
            @click="submit"
          >
            {{ busy ? '处理中…' : mode === 'delete' ? '确认删除' : '保存' }}
          </NButton>
        </div>
      </fieldset>
    </div>
  </NModal>
</template>

<style scoped>
.dataset-dialog {
  width: 440px;
  max-width: calc(100vw - 48px);
  max-height: calc(100dvh - 48px);
  padding: 24px;
  overflow: auto;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-xl);
}
.dataset-dialog h2 {
  margin: 0 0 16px;
  font-size: var(--text-lg);
  font-weight: 600;
  letter-spacing: -0.01em;
}
.dialog-lead {
  margin: 0 0 16px;
  color: var(--ink-3);
  font-size: var(--text-sm);
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.dataset-dialog label {
  display: block;
  margin-bottom: 8px;
  color: var(--ink-2);
  font-size: var(--text-sm);
  font-weight: 600;
}
.dialog-error {
  margin-top: 12px;
}
.dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 24px;
}
fieldset {
  border: 0;
  padding: 0;
  margin: 0;
  min-width: 0;
}
</style>
