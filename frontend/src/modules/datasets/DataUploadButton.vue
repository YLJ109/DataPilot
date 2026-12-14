<script setup lang="ts">
import { ref } from 'vue'
import { NButton } from 'naive-ui'
import AppIcon from '@/shared/ui/AppIcon.vue'
import DatasetBatchDialog from './DatasetBatchDialog.vue'
withDefaults(
  defineProps<{
    label?: string
    secondary?: boolean
    disabled?: boolean
    size?: 'small' | 'medium' | 'large'
  }>(),
  { label: '上传数据', secondary: false, disabled: false, size: 'medium' },
)
const emit = defineEmits<{ changed: [] }>()
const open = ref(false),
  input = ref<HTMLInputElement>(),
  dialog = ref<InstanceType<typeof DatasetBatchDialog>>()
function openPicker() {
  if (dialog.value?.hasUnfinished()) {
    open.value = true
    return
  }
  input.value?.click()
}
function choose(event: Event) {
  const target = event.target as HTMLInputElement
  const files = Array.from(target.files || [])
  target.value = ''
  if (files.length) dialog.value?.acceptFiles(files)
}
defineExpose({ openPicker })
</script>
<template>
  <NButton
    :type="secondary ? 'default' : 'primary'"
    :size="size"
    :disabled="disabled"
    @click="openPicker"
    ><template #icon><AppIcon name="upload" /></template>{{ label }}</NButton
  ><input
    ref="input"
    hidden
    type="file"
    multiple
    accept=".csv,.xlsx"
    :disabled="disabled"
    aria-label="上传数据文件"
    @change="choose"
  /><DatasetBatchDialog ref="dialog" v-model:show="open" @changed="emit('changed')" />
</template>
